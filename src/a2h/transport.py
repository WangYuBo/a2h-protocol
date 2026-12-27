"""Reference-grade transport-binding simulators for A2H v0.1.

This module models moving existing ``a2h/0.1`` JSON messages between Agents
over an in-memory queue or a local loopback HTTP endpoint. It is intended for
tests and examples: it simulates offline queuing, duplicate delivery and
idempotent retries without defining a production transport binding.

The wire format is unchanged: every outgoing message is checked with
:func:`a2h.schema.validate_message` before it can be queued or sent, and
replay/session semantics remain the responsibility of
:func:`a2h.session.validate_transcript`. No TLS, authentication, encryption,
persistence or cross-process delivery is provided.
"""

from __future__ import annotations

import copy
import json
import math
import socket
import threading
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Iterable, Protocol

from .errors import ProtocolError
from .schema import validate_message
from .session import TranscriptResult, validate_transcript

DEFAULT_MAX_BODY_BYTES = 1024 * 1024
DEFAULT_TIMEOUT_SECONDS = 5.0

# Responses are small simulator payloads; this separate cap only protects the
# client from a misbehaving peer and is not the request-body limit.
_MAX_RESPONSE_BYTES = 16 * 1024 * 1024

MessageInput = dict[str, Any] | str | bytes


class TransportError(RuntimeError):
    """A transport-level failure with a stable machine-readable code.

    Schema and session-rule failures raised before sending stay
    :class:`ProtocolError`. Transport failures include malformed JSON framing
    (``invalid_json``), request limits (``payload_too_large``), timeouts
    (``timeout``) and unreachable endpoints (``connection_failed``).
    """

    def __init__(self, code: str, message: str) -> None:
        super().__init__(f"[{code}] {message}")
        self.code = code
        self.detail = message


@dataclass(frozen=True)
class DeliveryReceipt:
    """Transport-level acknowledgement that a message entered an inbox."""

    message_id: str
    recipient: str
    copies: int = 1


class Transport(Protocol):
    """Structural interface shared by the transport simulators."""

    def send(self, message: MessageInput, *, copies: int = 1) -> DeliveryReceipt:
        ...

    def fetch(self, agent_id: str) -> list[dict[str, Any]]:
        ...


def _check_copies(copies: int) -> int:
    if not isinstance(copies, int) or isinstance(copies, bool) or copies < 1:
        raise TransportError("invalid_copies", "copies must be a positive integer")
    return copies


def _check_limit(max_body_bytes: int) -> int:
    if (
        not isinstance(max_body_bytes, int)
        or isinstance(max_body_bytes, bool)
        or max_body_bytes <= 0
    ):
        raise TransportError(
            "invalid_limit", "max_body_bytes must be a positive integer"
        )
    return max_body_bytes


def _check_timeout(timeout: float) -> float:
    if (
        not isinstance(timeout, (int, float))
        or isinstance(timeout, bool)
        or not math.isfinite(timeout)
        or timeout <= 0
    ):
        raise TransportError("invalid_timeout", "timeout must be a positive number")
    return float(timeout)


def _check_agent_id(agent_id: str) -> str:
    if not isinstance(agent_id, str) or not agent_id:
        raise TransportError("invalid_agent_id", "agent_id must be a non-empty string")
    return agent_id


def _reject_json_constant(token: str) -> Any:
    raise ValueError(f"non-standard JSON constant {token!r}")


def _loads_strict(text: str) -> Any:
    return json.loads(text, parse_constant=_reject_json_constant)


def _decode_json_text(value: str | bytes) -> Any:
    if isinstance(value, bytes):
        try:
            text = value.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise TransportError(
                "invalid_json", f"message is not valid UTF-8: {exc}"
            ) from exc
    else:
        text = value
    try:
        return _loads_strict(text)
    except (json.JSONDecodeError, ValueError, RecursionError) as exc:
        raise TransportError("invalid_json", f"message is not valid JSON: {exc}") from exc


def _prepare_message(message: MessageInput) -> dict[str, Any]:
    """Validate a v0.1 message and return an isolated wire-format copy."""
    if isinstance(message, (str, bytes)):
        parsed = _decode_json_text(message)
        if not isinstance(parsed, dict):
            raise ProtocolError("invalid_message", "message must be a JSON object")
        validate_message(parsed)
        return parsed
    if isinstance(message, dict):
        try:
            wire = json.dumps(message, ensure_ascii=False, allow_nan=False)
        except (TypeError, ValueError, RecursionError) as exc:
            raise TransportError(
                "invalid_json", f"message is not JSON-serializable: {exc}"
            ) from exc
        parsed = json.loads(wire)
        validate_message(parsed)
        return parsed
    raise ProtocolError(
        "invalid_message", "message must be a JSON object or JSON text"
    )


def make_retry(
    message: MessageInput,
    *,
    new_id: str | None = None,
    sent_at: str | None = None,
) -> dict[str, Any]:
    """Return a valid idempotent-retry copy of an existing message.

    The copy keeps the sender-scoped ``idempotency_key`` and every semantic
    field. Only ``id`` and optionally ``sent_at`` change, matching the retry
    rule implemented by :func:`a2h.session.validate_transcript`. By default
    the retry gets ``<original-id>_retry`` as its message id; changing
    ``sent_at`` while keeping the original id is rejected because replay would
    correctly treat that as a conflicting reuse of the id.
    """
    prepared = _prepare_message(message)
    retry = copy.deepcopy(prepared)
    retry["id"] = new_id if new_id is not None else f"{prepared['id']}_retry"
    if sent_at is not None:
        retry["sent_at"] = sent_at
    if retry["id"] == prepared["id"] and retry["sent_at"] != prepared["sent_at"]:
        raise TransportError(
            "invalid_retry",
            "a retry that changes sent_at must use a new message id",
        )
    validate_message(retry)
    return retry


class _MailboxStore:
    """Thread-safe per-agent FIFO inboxes shared by the simulators."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._inboxes: dict[str, deque[dict[str, Any]]] = {}

    def enqueue(self, message: dict[str, Any], copies: int) -> int:
        recipient = message["to"]["agent_id"]
        with self._lock:
            inbox = self._inboxes.setdefault(recipient, deque())
            for _ in range(copies):
                inbox.append(copy.deepcopy(message))
            return len(inbox)

    def drain(self, agent_id: str) -> list[dict[str, Any]]:
        with self._lock:
            inbox = self._inboxes.get(agent_id)
            if not inbox:
                return []
            messages = list(inbox)
            inbox.clear()
            return messages

    def pending(self, agent_id: str) -> int:
        with self._lock:
            inbox = self._inboxes.get(agent_id)
            return len(inbox) if inbox is not None else 0


class InMemoryTransport:
    """In-memory, per-agent queued transport for testing v0.1 transcripts.

    Messages are queued in send order for ``message.to.agent_id`` and remain
    there until that agent calls :meth:`fetch`. Several agents can share one
    transport; each inbox is isolated. The transport does not deduplicate
    deliveries or interpret session state.
    """

    def __init__(self) -> None:
        self._store = _MailboxStore()

    def send(self, message: MessageInput, *, copies: int = 1) -> DeliveryReceipt:
        """Validate and enqueue ``message`` (validated copies) for its recipient.

        Schema violations raise :class:`ProtocolError` and malformed framing
        raises :class:`TransportError`; nothing is queued in either case.
        ``copies`` simulates duplicate delivery of the same wire message.
        """
        copies = _check_copies(copies)
        prepared = _prepare_message(message)
        self._store.enqueue(prepared, copies)
        return DeliveryReceipt(
            message_id=prepared["id"],
            recipient=prepared["to"]["agent_id"],
            copies=copies,
        )

    def fetch(self, agent_id: str) -> list[dict[str, Any]]:
        """Drain and return queued messages for ``agent_id`` in FIFO order."""
        _check_agent_id(agent_id)
        return self._store.drain(agent_id)

    def pending(self, agent_id: str) -> int:
        """Return the number of queued messages waiting for ``agent_id``."""
        _check_agent_id(agent_id)
        return self._store.pending(agent_id)


class _LoopbackHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(
        self,
        server_address: tuple[str, int],
        handler_class: type[BaseHTTPRequestHandler],
        *,
        store: _MailboxStore,
        max_body_bytes: int,
        request_timeout: float,
    ) -> None:
        self.store = store
        self.max_body_bytes = max_body_bytes
        self.request_timeout = request_timeout
        super().__init__(server_address, handler_class)


class _HttpTransportHandler(BaseHTTPRequestHandler):
    server_version = "A2HTransportSimulator/0.1"
    sys_version = ""

    def setup(self) -> None:
        super().setup()
        try:
            self.connection.settimeout(self.server.request_timeout)  # type: ignore[attr-defined]
        except Exception:
            self.close_connection = True
            raise

    def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
        # Keep test output quiet; this is a local simulator.
        return

    # --- response helpers -------------------------------------------------

    def _send_json(
        self,
        status: int,
        payload: dict[str, Any],
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        try:
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Connection", "close")
            if headers:
                for name, value in headers.items():
                    self.send_header(name, value)
            self.end_headers()
            if self.command != "HEAD":
                self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.close_connection = True

    def _error(
        self,
        status: int,
        code: str,
        message: str,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        self._send_json(
            status,
            {"ok": False, "error": {"code": code, "message": message}},
            headers=headers,
        )

    # --- request helpers --------------------------------------------------

    def _read_body(self) -> bytes | None:
        if self.headers.get("Transfer-Encoding"):
            self._error(
                400,
                "unsupported_transfer_encoding",
                "chunked request bodies are not supported",
            )
            return None
        raw_length = self.headers.get("Content-Length")
        if raw_length is None:
            self._error(411, "length_required", "Content-Length header is required")
            return None
        try:
            length = int(raw_length)
        except (TypeError, ValueError):
            self._error(
                400,
                "invalid_content_length",
                f"invalid Content-Length header: {raw_length!r}",
            )
            return None
        if length < 0:
            self._error(
                400,
                "invalid_content_length",
                "Content-Length must not be negative",
            )
            return None
        max_body_bytes = self.server.max_body_bytes  # type: ignore[attr-defined]
        if length > max_body_bytes:
            self._error(
                413,
                "payload_too_large",
                f"request body of {length} bytes exceeds limit of "
                f"{max_body_bytes} bytes",
            )
            return None
        try:
            body = self.rfile.read(length)
        except TimeoutError:
            self._error(408, "request_timeout", "timed out while reading request body")
            return None
        except OSError as exc:
            self._error(400, "incomplete_body", f"failed to read request body: {exc}")
            return None
        if len(body) != length:
            self._error(
                400,
                "incomplete_body",
                f"expected {length} body bytes, received {len(body)}",
            )
            return None
        return body

    # --- routing ----------------------------------------------------------

    def do_POST(self) -> None:  # noqa: N802
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != "/messages":
            self._error(404, "not_found", f"unknown path {parts.path!r}")
            return
        content_type = self.headers.get("Content-Type", "")
        media_type = content_type.split(";", 1)[0].strip().lower()
        if media_type != "application/json":
            self._error(
                415,
                "unsupported_media_type",
                "Content-Type must be application/json",
            )
            return
        raw = self._read_body()
        if raw is None:
            return
        try:
            parsed = _decode_json_text(raw)
            message = _prepare_message(parsed)
        except ProtocolError as exc:
            self._error(400, exc.code, exc.detail)
            return
        except TransportError as exc:
            self._error(400, exc.code, exc.detail)
            return
        self.server.store.enqueue(message, 1)  # type: ignore[attr-defined]
        recipient = message["to"]["agent_id"]
        self._send_json(
            202,
            {
                "ok": True,
                "message_id": message["id"],
                "recipient": recipient,
                "accepted": 1,
            },
        )

    def do_GET(self) -> None:  # noqa: N802
        parts = urllib.parse.urlsplit(self.path)
        if parts.path != "/inbox":
            self._error(404, "not_found", f"unknown path {parts.path!r}")
            return
        query = urllib.parse.parse_qs(parts.query, keep_blank_values=True)
        agents = query.get("agent_id")
        if not agents or len(agents) != 1 or not agents[0]:
            self._error(
                400,
                "invalid_request",
                "query parameter 'agent_id' is required exactly once",
            )
            return
        agent_id = agents[0]
        messages = self.server.store.drain(agent_id)  # type: ignore[attr-defined]
        self._send_json(
            200,
            {"ok": True, "agent_id": agent_id, "messages": messages},
        )

    def _method_not_allowed(self) -> None:
        self._error(
            405,
            "method_not_allowed",
            f"method {self.command} is not supported",
            headers={"Allow": "GET, POST"},
        )

    do_PUT = _method_not_allowed
    do_DELETE = _method_not_allowed
    do_PATCH = _method_not_allowed
    do_OPTIONS = _method_not_allowed
    do_HEAD = _method_not_allowed


class HttpTransportServer:
    """Loopback HTTP server exposing ``POST /messages`` and ``GET /inbox``.

    The server binds only to 127.0.0.1 and uses port 0 by default, so every
    instance receives a free ephemeral port. Accepted messages live only in
    memory. Use it as a context manager or call :meth:`start` / :meth:`stop`.
    """

    def __init__(
        self,
        *,
        port: int = 0,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        if (
            not isinstance(port, int)
            or isinstance(port, bool)
            or port < 0
            or port > 65535
        ):
            raise TransportError("invalid_port", "port must be between 0 and 65535")
        self._port = port
        self._max_body_bytes = _check_limit(max_body_bytes)
        self._timeout = _check_timeout(timeout)
        self._store = _MailboxStore()
        self._server: _LoopbackHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._server is not None

    @property
    def port(self) -> int:
        server = self._server
        if server is None:
            raise TransportError(
                "server_not_running", "HTTP transport server is not running"
            )
        return int(server.server_address[1])

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self.port}"

    def start(self) -> HttpTransportServer:
        with self._lock:
            if self._server is not None:
                return self
            try:
                server = _LoopbackHTTPServer(
                    ("127.0.0.1", self._port),
                    _HttpTransportHandler,
                    store=self._store,
                    max_body_bytes=self._max_body_bytes,
                    request_timeout=self._timeout,
                )
            except OSError as exc:
                raise TransportError(
                    "server_start_failed",
                    f"cannot bind 127.0.0.1:{self._port}: {exc}",
                ) from exc
            thread = threading.Thread(
                target=server.serve_forever,
                kwargs={"poll_interval": 0.05},
                name="a2h-transport-http",
                daemon=True,
            )
            try:
                thread.start()
            except BaseException:
                server.server_close()
                raise
            self._server = server
            self._thread = thread
            return self

    def stop(self) -> None:
        with self._lock:
            server = self._server
            thread = self._thread
            self._server = None
            self._thread = None
        if server is None:
            return
        try:
            if thread is not None and thread.is_alive():
                server.shutdown()
            if thread is not None:
                thread.join(timeout=5.0)
        finally:
            server.server_close()

    def __enter__(self) -> HttpTransportServer:
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()


class HttpTransportClient:
    """Stdlib loopback HTTP client for :class:`HttpTransportServer`."""

    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
    ) -> None:
        if not isinstance(base_url, str) or not base_url:
            raise TransportError(
                "invalid_base_url", "base_url must be a non-empty string"
            )
        parsed = urllib.parse.urlsplit(base_url)
        if parsed.scheme != "http":
            raise TransportError(
                "invalid_base_url", "base_url must use the http:// scheme"
            )
        if parsed.hostname not in ("127.0.0.1", "localhost"):
            raise TransportError(
                "invalid_base_url",
                "base_url must target loopback (127.0.0.1 or localhost)",
            )
        if parsed.query or parsed.fragment or parsed.path not in ("", "/"):
            raise TransportError(
                "invalid_base_url",
                "base_url must contain only scheme, loopback host and port",
            )
        try:
            port = parsed.port
        except ValueError as exc:
            raise TransportError("invalid_base_url", f"invalid port: {exc}") from exc
        host = parsed.hostname
        if port is None:
            self.base_url = f"http://{host}"
        else:
            self.base_url = f"http://{host}:{port}"
        self._timeout = _check_timeout(timeout)
        self._max_body_bytes = _check_limit(max_body_bytes)
        # Ignore environment proxies for loopback traffic.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def send(self, message: MessageInput, *, copies: int = 1) -> DeliveryReceipt:
        """Validate ``message`` and POST it to the server ``copies`` times."""
        copies = _check_copies(copies)
        prepared = _prepare_message(message)
        try:
            body = json.dumps(
                prepared,
                ensure_ascii=False,
                allow_nan=False,
                separators=(",", ":"),
            ).encode("utf-8")
        except (TypeError, ValueError, RecursionError) as exc:
            raise TransportError(
                "invalid_json", f"message is not JSON-serializable: {exc}"
            ) from exc
        if len(body) > self._max_body_bytes:
            raise TransportError(
                "payload_too_large",
                f"encoded message is {len(body)} bytes, limit is "
                f"{self._max_body_bytes} bytes",
            )
        recipient = prepared["to"]["agent_id"]
        for _ in range(copies):
            data = self._request_json(
                "POST",
                f"{self.base_url}/messages",
                body=body,
                headers={
                    "Content-Type": "application/json",
                    "Accept": "application/json",
                },
            )
            if data.get("ok") is not True:
                raise TransportError(
                    "invalid_response", f"unexpected server response: {data!r}"
                )
            if data.get("message_id") != prepared["id"]:
                raise TransportError(
                    "invalid_response",
                    "server acknowledged a different message_id",
                )
            if data.get("recipient") != recipient:
                raise TransportError(
                    "invalid_response",
                    "server acknowledged a different recipient",
                )
        return DeliveryReceipt(
            message_id=prepared["id"],
            recipient=recipient,
            copies=copies,
        )

    def fetch(self, agent_id: str) -> list[dict[str, Any]]:
        """Drain ``agent_id``'s inbox through ``GET /inbox``."""
        _check_agent_id(agent_id)
        query = urllib.parse.urlencode({"agent_id": agent_id})
        data = self._request_json(
            "GET",
            f"{self.base_url}/inbox?{query}",
            headers={"Accept": "application/json"},
        )
        if data.get("ok") is not True:
            raise TransportError(
                "invalid_response", f"unexpected server response: {data!r}"
            )
        if data.get("agent_id") != agent_id:
            raise TransportError(
                "invalid_response", "server returned an inbox for a different agent_id"
            )
        messages = data.get("messages")
        if not isinstance(messages, list) or not all(
            isinstance(item, dict) for item in messages
        ):
            raise TransportError(
                "invalid_response", "server returned a malformed inbox payload"
            )
        return messages

    def _request_json(
        self,
        method: str,
        url: str,
        *,
        body: bytes | None = None,
        headers: dict[str, str] | None = None,
    ) -> dict[str, Any]:
        request = urllib.request.Request(
            url, data=body, method=method, headers=headers or {}
        )
        try:
            with self._opener.open(request, timeout=self._timeout) as response:
                status = int(getattr(response, "status", 0))
                raw = response.read(_MAX_RESPONSE_BYTES + 1)
        except urllib.error.HTTPError as exc:
            try:
                error_body = exc.read(_MAX_RESPONSE_BYTES + 1)
            except OSError:
                error_body = b""
            finally:
                exc.close()
            code, detail = self._extract_error(exc.code, error_body)
            raise TransportError(code, detail) from exc
        except urllib.error.URLError as exc:
            reason = exc.reason
            if isinstance(reason, (TimeoutError, socket.timeout)):
                raise TransportError(
                    "timeout",
                    f"{method} {url} timed out after {self._timeout}s",
                ) from exc
            raise TransportError(
                "connection_failed", f"{method} {url} failed: {reason}"
            ) from exc
        except (TimeoutError, socket.timeout) as exc:
            raise TransportError(
                "timeout", f"{method} {url} timed out after {self._timeout}s"
            ) from exc
        except OSError as exc:
            raise TransportError(
                "connection_failed", f"{method} {url} failed: {exc}"
            ) from exc
        if len(raw) > _MAX_RESPONSE_BYTES:
            raise TransportError(
                "response_too_large",
                f"HTTP response exceeds {_MAX_RESPONSE_BYTES} bytes",
            )
        if not 200 <= status < 300:
            raise TransportError(
                "invalid_response", f"unexpected HTTP status {status} from {url}"
            )
        try:
            decoded = _loads_strict(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError) as exc:
            raise TransportError(
                "invalid_response", f"server returned invalid JSON: {exc}"
            ) from exc
        if not isinstance(decoded, dict):
            raise TransportError(
                "invalid_response", "server returned a non-object JSON response"
            )
        return decoded

    @staticmethod
    def _extract_error(status: int, raw: bytes) -> tuple[str, str]:
        default_code = f"http_{status}"
        default_detail = f"HTTP {status} from transport server"
        try:
            decoded = _loads_strict(raw.decode("utf-8"))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return default_code, default_detail
        if isinstance(decoded, dict):
            error = decoded.get("error")
            if isinstance(error, dict):
                code = error.get("code")
                detail = error.get("message")
                if isinstance(code, str) and code and isinstance(detail, str):
                    return code, detail
        return default_code, default_detail


class LocalHttpTransport:
    """Convenience context manager combining the loopback server and client."""

    def __init__(
        self,
        *,
        max_body_bytes: int = DEFAULT_MAX_BODY_BYTES,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
    ) -> None:
        self._max_body_bytes = _check_limit(max_body_bytes)
        self._timeout = _check_timeout(timeout)
        self._server = HttpTransportServer(
            max_body_bytes=self._max_body_bytes,
            timeout=self._timeout,
        )
        self._client: HttpTransportClient | None = None
        self._lock = threading.Lock()

    @property
    def is_running(self) -> bool:
        return self._client is not None

    @property
    def base_url(self) -> str:
        return self._require_client().base_url

    def start(self) -> LocalHttpTransport:
        with self._lock:
            if self._client is not None:
                return self
            self._server.start()
            try:
                client = HttpTransportClient(
                    self._server.base_url,
                    timeout=self._timeout,
                    max_body_bytes=self._max_body_bytes,
                )
            except BaseException:
                self._server.stop()
                raise
            self._client = client
            return self

    def stop(self) -> None:
        with self._lock:
            self._client = None
        self._server.stop()

    def __enter__(self) -> LocalHttpTransport:
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, tb: Any) -> None:
        self.stop()

    def send(self, message: MessageInput, *, copies: int = 1) -> DeliveryReceipt:
        return self._require_client().send(message, copies=copies)

    def fetch(self, agent_id: str) -> list[dict[str, Any]]:
        return self._require_client().fetch(agent_id)

    def _require_client(self) -> HttpTransportClient:
        client = self._client
        if client is None:
            raise TransportError(
                "transport_not_started", "LocalHttpTransport is not started"
            )
        return client


def deliver_and_validate(
    transport: Transport,
    messages: Iterable[MessageInput],
    *,
    copies: int = 1,
) -> TranscriptResult:
    """Deliver messages in order through ``transport`` and replay them.

    Each message is sent and the recipient's inbox is drained immediately, so
    the resulting transcript preserves the supplied causal order when handed
    to :func:`a2h.session.validate_transcript`. ``copies`` requests duplicate
    deliveries of every message; replay counts the extras as duplicates. This
    assumes a fresh transport (or at least empty recipient inboxes); messages
    already queued for a recipient would be returned ahead of the new one.
    """
    copies = _check_copies(copies)
    delivered: list[dict[str, Any]] = []
    for message in messages:
        receipt = transport.send(message, copies=copies)
        received = transport.fetch(receipt.recipient)
        matching = sum(
            1 for item in received if item.get("id") == receipt.message_id
        )
        if matching < receipt.copies:
            raise TransportError(
                "delivery_lost",
                f"expected {receipt.copies} copy/copies of {receipt.message_id!r} "
                f"in {receipt.recipient!r}'s inbox, found {matching}",
            )
        delivered.extend(received)
    return validate_transcript(delivered)


__all__ = [
    "DEFAULT_MAX_BODY_BYTES",
    "DEFAULT_TIMEOUT_SECONDS",
    "DeliveryReceipt",
    "HttpTransportClient",
    "HttpTransportServer",
    "InMemoryTransport",
    "LocalHttpTransport",
    "MessageInput",
    "Transport",
    "TransportError",
    "deliver_and_validate",
    "make_retry",
]
