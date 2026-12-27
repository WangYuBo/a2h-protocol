"""Protocol errors raise a stable machine-readable code."""

from __future__ import annotations

from typing import Any


class ProtocolError(ValueError):
    """A schema or protocol rule violation.

    ``code`` and ``detail`` remain the stable legacy fields. Optional
    context (``path``, ``message_id``, ``message_index``) is exposed through
    :meth:`to_dict` for machine-readable consumers.
    """

    def __init__(
        self,
        code: str,
        detail: str,
        *,
        path: str | None = None,
        message_id: str | None = None,
        message_index: int | None = None,
    ) -> None:
        super().__init__(f"[{code}] {detail}")
        self.code = code
        self.detail = detail
        self.path = path
        self.message_id = message_id
        self.message_index = message_index

    def to_dict(self) -> dict[str, Any]:
        """Return a stable, JSON-serializable error object."""
        error: dict[str, Any] = {
            "code": self.code,
            "message": self.detail,
        }
        if self.path is not None:
            error["path"] = self.path
        if self.message_id is not None:
            error["message_id"] = self.message_id
        if self.message_index is not None:
            error["message_index"] = self.message_index
        return {"ok": False, "error": error}
