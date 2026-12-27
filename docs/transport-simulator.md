# 传输绑定模拟器（内存 / HTTP）

本文说明 [`src/a2h/transport.py`](../src/a2h/transport.py) 提供的参考级传输绑定**模拟器**。它对应 [`roadmap.md`](roadmap.md) 第 4 节“传输绑定的模拟器（内存/HTTP），保持 Schema 与会话语义不变”。

它是测试与演示工具，**不是生产传输绑定**，也没有定义 `roadmap.md` 1.1 中待定的首个传输绑定规范。

## 1. 用途与边界

模拟器用于把已有的 `a2h/0.1` JSON 消息从一方投递到另一方，并验证传输层没有改变 Schema 或会话语义：

- 内存传输：多 Agent 收件箱、离线队列、按投递顺序取件、重复投递与幂等重试模拟。
- HTTP 传输：仅绑定 `127.0.0.1` 的本地 loopback HTTP 收发，默认使用端口 `0` 避免端口冲突。
- 便捷函数 `deliver_and_validate()`：把消息序列经传输投递后再交给 `validate_transcript()` 回放，用于证明结果与直接回放一致。

明确**不提供**（这些仍属于后续传输绑定/安全设计）：

- 无 TLS、无身份认证、无消息签名、无加密、无可信时间戳。
- 无持久化：所有收件箱只在当前进程内存中，进程退出即丢失；不支持跨进程或远程投递。
- 无重试窗口、退避、TTL/过期清理、投递确认协议、背压或限流。
- 无元数据保护（填充、批量投递、盲路由等）。
- 不解决网络分区、乱序、并发合并或状态分歧；也不实现自动重排或冲突合并。

**Schema 与会话语义不变**：

- 传输的仍然是现有 v0.1 Envelope 与 payload；没有新增字段、消息类型或状态。
- 发送前调用 `a2h.schema.validate_message()` 校验线上格式；非法消息不会进入队列或被静默投递。
- 传输不解释会话状态。接收方/回放仍必须用 `a2h.session.validate_transcript()` 判断状态迁移、授权、因果顺序与幂等语义。
- `DeliveryReceipt` 或 HTTP `202` 只表示消息已进入收件箱，**不代表**对端已处理或在协议层接受。Schema 合法但会话非法（例如没有 `match.propose` 就发送 `match.respond`）的消息仍可被投递，随后由 `validate_transcript()` 报错（如 `unknown_session`）。
- 无认证意味着本机任何能访问该 loopback 端口的客户端都可以读取任意 `agent_id` 的收件箱；它只适合测试，不能用来承载真实个人数据。

## 2. 快速开始

### 2.1 内存传输与回放

```python
from a2h.demo import build_happy_path
from a2h.session import validate_transcript
from a2h.transport import InMemoryTransport, deliver_and_validate

messages = build_happy_path()
expected = validate_transcript(messages)

transport = InMemoryTransport()
result = deliver_and_validate(transport, messages)

assert result.summary() == expected.summary()
assert len(result.delivered) == len(messages)
```

手动收发、离线队列与多 Agent 收件箱：

```python
import json

from a2h.transport import InMemoryTransport

transport = InMemoryTransport()
receipt = transport.send(messages[0])              # 支持 dict
transport.send(json.dumps(messages[1]))            # 也支持 JSON 文本（str/bytes）

receipt.message_id, receipt.recipient, receipt.copies
transport.pending(receipt.recipient)                # 尚未取件的消息数

candidate_inbox = transport.fetch(candidate_agent_id)  # 按投递顺序取出并清空
assert transport.fetch(candidate_agent_id) == []      # 已取空
```

- 收件人由 `message["to"]["agent_id"]` 决定，每个 Agent 有独立收件箱。
- 消息在对方调用 `fetch()` 前一直保留在离线队列中。
- 每个收件箱内按投递（发送）顺序 FIFO 取件；`fetch()` 会取出并清空该收件箱。
- 入队和取件都会与外部对象隔离，调用方之后修改原 dict 不会影响已入队消息。

### 2.2 HTTP loopback 传输

推荐使用 `LocalHttpTransport` 上下文管理器，它组合了 `HttpTransportServer` 与 `HttpTransportClient`：

```python
from a2h.transport import LocalHttpTransport, deliver_and_validate

with LocalHttpTransport(timeout=5.0, max_body_bytes=1024 * 1024) as transport:
    print(transport.base_url)  # 例如 http://127.0.0.1:<系统分配端口>
    result = deliver_and_validate(transport, messages)
    inbox = transport.fetch(candidate_agent_id)
```

也可以分别使用服务端与客户端：

```python
from a2h.transport import HttpTransportClient, HttpTransportServer

with HttpTransportServer(timeout=5.0) as server:
    client = HttpTransportClient(server.base_url, timeout=5.0)
    client.send(messages[0])
    inbox = client.fetch(candidate_agent_id)
```

服务端只绑定 `127.0.0.1`，默认 `port=0`，由操作系统分配空闲端口；因此测试不需要固定端口，也不会与并行测试冲突。上下文退出时会停止 `serve_forever`、等待服务线程结束并关闭监听 socket。

HTTP 接口：

| 方法与路径 | 说明 |
|---|---|
| `POST /messages` | 请求体必须是 `Content-Type: application/json` 的单个消息对象。服务端会再次执行 `validate_message()`；通过后按 `to.agent_id` 入队，返回 `202`：`{"ok": true, "message_id": "...", "recipient": "...", "accepted": 1}`。 |
| `GET /inbox?agent_id=<urlencoded>` | 按投递顺序取出并清空该 Agent 的收件箱，返回 `200`：`{"ok": true, "agent_id": "...", "messages": [...]}`。未知 Agent 返回空列表。 |

客户端会拒绝非 `http://` 或非 loopback（`127.0.0.1` / `localhost`）的 `base_url`，并显式禁用环境代理（`ProxyHandler({})`），避免本机代理干扰 loopback 请求。

`HttpTransportClient.send()` 同时在本地检查请求体大小；服务端独立检查 `Content-Length`，即使绕过客户端直接发请求也会被拒绝。客户端请求超时由 `timeout`（秒）控制；服务端也设置连接读超时，避免慢连接长期占用处理线程。

接口返回的错误统一为 JSON：

```json
{"ok": false, "error": {"code": "payload_too_large", "message": "..."}}
```

常见状态与错误码：

| HTTP 状态 | 错误码示例 | 含义 |
|---|---|---|
| `400` | `invalid_json`、`schema_invalid`、`invalid_message`、`invalid_request`、`invalid_content_length`、`incomplete_body` | JSON 解析、Schema 或请求格式错误 |
| `404` | `not_found` | 未知路径 |
| `405` | `method_not_allowed` | 不支持的方法 |
| `408` | `request_timeout` | 读取请求体超时 |
| `411` | `length_required` | 缺少 `Content-Length` |
| `413` | `payload_too_large` | 请求体超过 `max_body_bytes` |
| `415` | `unsupported_media_type` | `POST /messages` 未使用 `application/json` |

客户端会把服务端错误转换为 `TransportError`（保留服务端 `error.code`），连接失败为 `connection_failed`，超时为 `timeout`。

## 3. API 摘要

所有公共入口均可从 `a2h.transport` 导入：

| 名称 | 说明 |
|---|---|
| `InMemoryTransport` | `send(message, *, copies=1) -> DeliveryReceipt`、`fetch(agent_id)`、`pending(agent_id)`。 |
| `HttpTransportServer` | 本地 loopback 服务；`start()` / `stop()` / 上下文管理器；提供 `base_url`、`port`、`is_running`。 |
| `HttpTransportClient` | 本地 loopback 客户端；`send(message, *, copies=1)`、`fetch(agent_id)`。 |
| `LocalHttpTransport` | 组合服务端与客户端的上下文管理器；暴露 `send()`、`fetch()`、`base_url`、`is_running`。 |
| `make_retry(message, *, new_id=None, sent_at=None)` | 构造幂等重试副本：保留发送方与 `idempotency_key`、全部语义字段；默认新 `id` 为 `<原 id>_retry`，可更新 `sent_at`。 |
| `deliver_and_validate(transport, messages, *, copies=1)` | 逐条发送并立即拉取收件箱，保持输入顺序后交给 `validate_transcript()` 回放。 |
| `DeliveryReceipt` | 传输层入箱确认：`message_id`、`recipient`、`copies`。 |
| `TransportError` | 传输层错误，带稳定 `code` 与 `detail`。 |

消息输入 `MessageInput` 可以是 `dict`、JSON 文本 `str` 或 UTF-8 `bytes`：

- 对 `dict`：先按严格 JSON 序列化（拒绝 NaN/Infinity 与不可序列化对象），再执行 `validate_message()`，入队的是隔离副本。
- 对 JSON 文本：严格要求 UTF-8 与标准 JSON；解析后执行 `validate_message()`。
- 顶层不是 JSON 对象时抛 `ProtocolError("invalid_message", ...)`；JSON 语法/编码错误抛 `TransportError("invalid_json", ...)`。
- Schema 校验失败抛 `ProtocolError`（由 `validate_message()` 产生，例如 `schema_invalid`），不会入队或发出网络请求。
- 其他传输参数错误（`invalid_copies`、`invalid_limit`、`invalid_timeout`、`invalid_agent_id`、非 loopback 的 `invalid_base_url` 等）抛 `TransportError`。

## 4. 失败、重试与离线队列语义

### 4.1 离线队列

- 发送成功后消息保存在收件人的内存收件箱中，直到对方调用 `fetch()`；对方不在线或尚未拉取不会丢失（仅限当前进程生命周期）。
- 收件箱按投递顺序 FIFO；不同 Agent 的收件箱互相隔离。
- 没有 TTL、自动过期、持久化或跨重启恢复。传输层也不替代会话过期检查——`expires_at` 仍由 `validate_transcript()` 按 `sent_at` 判断。
- 传输不会按 `sent_at` 重排，也不自动保证跨 Agent 的全局因果顺序。发送方/调用方需要按因果顺序投递；`deliver_and_validate()` 通过“发送一条立即拉取该收件人”的方式保持输入顺序，并假设收件箱初始为空（若收件人已有排队消息，会先返回旧消息）。

### 4.2 重复投递与幂等重试

传输层**故意不去重**，以便测试接收方/回放的幂等逻辑：

- `copies=N`（内存）或 `send(..., copies=N)`（HTTP，会连续 POST N 次）模拟同一条消息被重复投递；收件箱中会出现 N 份相同消息。
- `make_retry()` 模拟“重试使用同一 `idempotency_key`”：保留 `(from.agent_id, idempotency_key)` 与语义内容，只替换 `id`（以及可选的 `sent_at`）。也可用 `new_id=原 id` 且不改 `sent_at` 制造完全相同的重复投递。
- 回放时：
  - 相同 `id` 且内容完全相同：`validate_transcript()` 忽略并计入 `duplicates`；
  - 新 `id` + 同 `(from.agent_id, idempotency_key)` + 语义内容相同：视为幂等重试，忽略并计入 `duplicates`；
  - 同 `id` 不同内容：报 `duplicate_message_id`；
  - 同幂等键但语义内容不同：报 `idempotency_conflict`。
- 例如对完整 happy-path 使用 `copies=2`，回放后 `duplicates == 15`、`delivered == 15`，会话状态与直接回放完全一致。
- 传输不会记录或重发去重状态；冲突仍由回放暴露（测试覆盖了这一点）。
- `make_retry()` 若保持原 `id` 却修改 `sent_at`，会提前抛 `TransportError("invalid_retry")`，因为回放会把这种组合判定为 `duplicate_message_id`。

### 4.3 失败与部分投递

- 单条消息校验失败时会在入队/发送前被拒绝，不会留下半条消息。
- HTTP 一次 `copies>1` 会顺序发出多个 POST；它不是事务性的。若后续 POST 失败，前面已成功的副本可能仍在收件箱中——这与真实重复投递一致。
- `deliver_and_validate()` 若发现拉取到的消息副本数少于 `receipt.copies`，会抛 `TransportError("delivery_lost")`。
- `HttpTransportClient` 在本地校验通过后才发起请求；服务端仍会独立复验，防止绕过客户端的非法消息被投递。

## 5. 与 `validate_transcript` 的关系

分层职责：

```text
消息构造
  └─ validate_message()        # 发送前检查线上 Schema（模拟器调用）
       └─ 传输（内存队列 / loopback HTTP）
            └─ 收件方取件
                 └─ validate_transcript()  # Schema + 因果顺序 + 状态机 + 授权 + 幂等
```

`deliver_and_validate()` 是连接两层的便捷函数：

```python
from a2h.session import validate_transcript
from a2h.transport import InMemoryTransport, deliver_and_validate

direct = validate_transcript(messages)
via_transport = deliver_and_validate(InMemoryTransport(), messages)

assert via_transport.summary() == direct.summary()
assert via_transport.delivered == messages
```

它只改变消息的“投递路径”，不改变消息内容或校验器规则。因此：

- 合法且有序的序列通过内存或 HTTP 投递后，回放出的会话状态、授权、披露与关闭原因与直接回放一致。
- 重复投递与幂等重试只增加 `duplicates`，不改变会话状态；语义冲突仍按原错误码报错。
- 乱序或缺少前置消息的序列可能仍被传输接受（Schema 合法即可），但回放会报 `unknown_session`、`invalid_reply_to`、`causal_time` 等错误。
- 传输层不保存会话状态，也不参与状态推导；每个接收方仍应根据自己观察到的有序日志调用 `validate_transcript()`。

## 6. 测试与后续

测试位于 [`tests/test_transport.py`](../tests/test_transport.py)，使用标准库 `unittest`，覆盖：

- 通过内存传输逐条投递 `build_happy_path()` 与读取 `examples/minimal-path.jsonl`（包括 JSON 文本输入），回放结果与直接 `validate_transcript()` 一致；
- 多 Agent 收件箱隔离、离线队列保留与 FIFO 取件、调用方修改隔离；
- 重复投递、同 `idempotency_key` 重试与冲突在回放中的行为；
- 非法消息在发送前被拒（`ProtocolError` / `TransportError`），以及服务端独立校验；
- HTTP loopback（端口 `0`、后台线程）的 POST/GET、离线收件箱、重复/重试、请求体限制、连接超时、错误响应与上下文关闭后的线程/socket 释放。

运行：

```sh
uv run --offline python -m unittest discover -s tests -p 'test_transport.py' -v
```

`roadmap.md` 1.1 中的生产传输绑定事项（HTTPS/TLS、认证与 `agent_id` 绑定、消息签名、可信时间、重试窗口、中继与端到端加密等）仍待设计；本模拟器不应被当作这些问题的答案。
