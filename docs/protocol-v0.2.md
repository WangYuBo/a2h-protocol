# A2H 协议规范 v0.2（实验性草案）

本页定义 **`a2h/0.2`**：在 [v0.1](protocol.md) 的承诺前会话语义之上，加入**签名的可携带 transcript**、**固定的密钥信任清单**与**可验证的授权回执**。面试、评估、Offer 等承诺层动作仍不在本版范围内。

- **协议标识**：`a2h/0.2`
- **状态**：实验性草案（Draft）。字段、状态机和规则可能在不保留兼容性的情况下变化。
- **英文参考译本**：[`protocol-v0.2.en.md`](protocol-v0.2.en.md)；v0.1 的英文参考译本见 [`protocol.en.md`](protocol.en.md)。
- **规范性用词**：MUST / MUST NOT / SHOULD / SHOULD NOT / MAY 按其通常含义解释。
- **配套产物**：`schemas/v0.2/` 是 `a2h/0.2` 线格式的机器可读定义；`src/a2h/v02.py` 是参考验证器与签名辅助模块；`examples/v02/` 是虚构的签名示例。
- **与前版的关系**：`a2h/0.2` 与 `a2h/0.1`、M1 的 `a2h/0.2-m1` **线格式不兼容**，消息、公钥与验证器不得混用。`a2h/0.2` 的 `authorization.receipt` 与 M1 的审批回执也是不同格式。

## 1. 范围

v0.2 覆盖与 v0.1 相同的四个状态（`proposed` → `negotiating` → `introduced` / `closed`）和 11 种消息类型、相同的字段选择器与协议级字段保护：

- `contact.*` MUST NOT 进入通用披露；联系方式只能走 `introduce.* → contact.share`。
- 对 `identity.*`、`compensation.*` 的披露授权，以及 `introduce.propose`、接受型 `introduce.respond`，MUST 使用 `mode="human"`。
- 对话（`dialogue.message`）永远不产生授权、审批或状态迁移。

除下文列出的变更外，v0.1 规范（[`protocol.md`](protocol.md)）中关于 Intent、消息字段、状态机、字段选择器、目的限制、撤回与数据生命周期的条款继续适用，但标识与线格式以本页为准。v0.2 的 `validate_transcript` 语义回放直接复用 v0.1 的会话状态机实现，仅替换消息校验器与授权回执校验层。

v0.2 仍**不**定义：承诺层（面试/评估/Offer）、发现层注册中心、生产级传输绑定与可信时间戳、在线 PKI/CA、端到端加密、删除证明、匹配算法与公平性。

## 2. 规范 JSON 与签名行

### 2.1 规范 JSON（canonical JSON）

`a2h/0.2` 的每个 transcript 行、签名头、授权回执与签名输入 MUST 使用同一规范 JSON 子集：

- 值只能是 JSON 对象、数组、字符串、`true`、`false`、`null` 与**安全整数**（绝对值 ≤ 2^53−1）。
- MUST NOT 包含浮点数、`NaN`、`Infinity` 或非字符串对象键。
- 对象键按 Unicode 码点升序递归排序；无多余空白；分隔符为 `,` 与 `:`；字符串按 UTF-8 直接输出非 ASCII 字符（不做 `\uXXXX` 转义，只转义 JSON 必需的字符）。
- 每个 transcript 行以 UTF-8 编码，以单个 LF 结尾；MUST NOT 出现 CR 或空行。
- 验证器 MUST 把解析后的对象重新规范化为字节并与原始行逐字节比较，不一致即拒绝（防止同一语义多种编码）。

参考实现：`a2h.v02.canonical_json`。

### 2.2 签名行（row）

每行是一个对象：

```json
{
  "body": {
    "protocol": "a2h/0.2",
    "prev": "-",
    "id": "msg_001",
    "type": "match.propose",
    "session_id": "ses_demo_20261225_001",
    "from": {"agent_id": "https://agents.example/recruiter/demo-01", "role": "recruiter"},
    "to": {"agent_id": "https://agents.example/candidate/demo-01", "role": "candidate"},
    "sent_at": "2026-12-25T09:00:00Z",
    "idempotency_key": "idem_msg_001",
    "payload": {}
  },
  "sig": "<base64url(header)>..<base64url(signature)>"
}
```

- `body` 字段与 v0.1 Envelope 相同，另加 `prev`；`protocol` 固定为 `"a2h/0.2"`；Schema 见 `schemas/v0.2/row.schema.json`（`$defs.body`）。
- `payload` 按 `type` 用 `schemas/v0.2/payloads/<type>.schema.json` 校验。
- `prev`：首行为 `"-"`；其后每一行 MUST 等于**前一行规范 JSON 字节**（不含 LF）的 SHA-256 小写十六进制。它提供追加式顺序与篡改/缺行检测，不构成在线共识。

### 2.3 消息签名

`sig` 是 Ed25519 分离载荷 JWS 风格签名：

1. 签名头（规范 JSON）严格为 `{"alg":"EdDSA","kid":"<key id>","typ":"a2h-v02-msg"}`；
2. `h = base64url(canonical_json(header))`（无 `=` 填充）；
3. 签名输入为 ASCII 字节 `h + "." + base64url(canonical_json(body))`；
4. `sig = h + ".." + base64url(Ed25519_sign(signing_input))`；Ed25519 签名固定 64 字节，base64url 无填充为 86 字符。
5. base64url MUST 是无填充、规范（重新编码结果必须完全相同）的编码。

验证器 MUST 用信任清单中**属于 `body.from.agent_id` 且 `use="message"`** 的公钥按 `kid` 选择并验证签名；同一 `kid` 不能有其他用途或属于其他 Agent。

## 3. 信任清单（trust manifest）

`a2h/0.2` 离线验证使用一个通过独立可信渠道固定（pinned）的 JSON 文件，Schema 见 `schemas/v0.2/trust.schema.json`：

```json
{
  "protocol": "a2h/0.2",
  "agents": {
    "https://agents.example/recruiter/demo-01": {
      "keys": [
        {"kid": "recruiter-message", "use": "message", "public_key": "-----BEGIN PUBLIC KEY-----\n..."},
        {"kid": "recruiter-human", "use": "human", "public_key": "-----BEGIN PUBLIC KEY-----\n..."},
        {"kid": "recruiter-policy", "use": "policy", "public_key": "-----BEGIN PUBLIC KEY-----\n..."}
      ]
    }
  }
}
```

规范要求：

- 公钥为 Ed25519 SubjectPublicKeyInfo PEM；`use` 取 `message`、`human` 或 `policy`。
- `kid` 在整个清单中 MUST 唯一；所有公钥原始字节 MUST 不同（同一公钥不得跨 Agent 或跨用途复用），强制消息密钥、人工审批密钥与策略密钥分离。
- 同一 Agent 同一用途允许配置多个密钥以支持轮换；验证器按 `kid` 选择。
- 信任清单的规范指纹定义为 `SHA-256(canonical_json(manifest))` 的小写十六进制。依赖方 MUST 通过独立可信渠道（例如现有业务关系、线下核对）固定该指纹；`a2h verify-v02 --trust-sha256 <hex>` 可校验指纹。参考实现**不**提供 DNS/HTTPS/CA 绑定、在线密钥目录或撤销列表；轮换或撤销通过更新并重新固定清单完成。
- `agent_id` 与真实企业/个人身份的绑定仍依赖部署方；清单固定的是公钥与不透明 `agent_id` 的对应关系。

## 4. 可验证授权回执

### 4.1 授权对象

v0.2 中 `disclosure.respond(grant).grant.authorization`、`introduce.propose.authorization` 与接受型 `introduce.respond.authorization` 的结构升级为：

```json
{
  "mode": "human",
  "ref": "rcpt_msg_006",
  "receipt": {
    "header": {"alg": "EdDSA", "kid": "recruiter-human", "typ": "a2h-v02-auth"},
    "payload": { ... },
    "signature": "<base64url(64-byte Ed25519 signature)>"
  }
}
```

- `mode` 只能是 `policy` 或 `human`；`introduce.propose` 与接受型 `introduce.respond` 仍只允许 `human`（Schema 强制）。
- `ref` MUST 等于 `receipt.payload.receipt_id`。
- `receipt.header` 严格为 `{"alg":"EdDSA","kid":"<key id>","typ":"a2h-v02-auth"}`。
- `receipt.signature` 是 Ed25519 对下列字节的签名：
  `b"a2h-v02-authorization\n" + canonical_json(header) + b"." + canonical_json(payload)`。
- 验证器 MUST 用信任清单中**属于消息发送方 `from.agent_id` 且 `use` 等于 `mode`（`human` 或 `policy`）** 的公钥验证回执签名。因此 `policy` 与 `human` 的密码学证据由不同用途的固定公钥区分，而不是由字符串自称。

### 4.2 回执 payload

Schema 见 `schemas/v0.2/receipt.schema.json`（并内嵌于各 payload Schema 的 `$defs`）。精确键集合：

| 字段 | 说明 |
|---|---|
| `protocol` | 固定 `"a2h/0.2"`。 |
| `receipt_id` | 回执唯一 ID，MUST 等于 `authorization.ref`。 |
| `mode` | `policy` 或 `human`，MUST 等于 `authorization.mode`。 |
| `session_id` | MUST 等于消息 `body.session_id`。 |
| `action` | MUST 等于消息 `body.type`，取 `disclosure.respond`、`introduce.propose`、`introduce.respond`。 |
| `purpose` | `disclosure.respond` 时 MUST 等于 `grant.purpose`；其余动作为 `null`。 |
| `fields` | `disclosure.respond` 时 MUST 与 `grant.fields` 为同一集合（验证器比较排序后列表）；其余动作为 `[]`。 |
| `scope` | 动作相关绑定对象，见 4.3。 |
| `subject_hash` | 动作绑定主体的 SHA-256 小写十六进制，见 4.3。 |
| `issued_at` / `expires_at` | 带时区 RFC 3339 时间；`expires_at > issued_at`，且消息 `sent_at` MUST 满足 `issued_at <= sent_at <= expires_at`。 |
| `principal` | 委托人/审批主体的不透明标识（如 `principal:recruiter-demo`）；不是协议验证的身份。 |
| `agent_id` | MUST 等于消息发送方 `from.agent_id`。 |
| `nonce` | 可选不透明字符串；用于部署方附加防重放随机数。 |

### 4.3 主体哈希与 scope

`subject_hash = SHA-256(canonical_json(subject))` 的小写十六进制。`subject` 排除 `authorization` 自身（避免循环）与其他可变元数据（消息 `id`、`sent_at`、`idempotency_key`），按消息类型定义为：

- **`disclosure.respond`（仅 `decision=grant`）**：

  ```json
  {
    "action": "disclosure.respond",
    "session_id": "<body.session_id>",
    "reply_to": "<body.reply_to>",
    "request_id": "<payload.request_id>",
    "grant": {
      "grant_id": "<payload.grant.grant_id>",
      "fields": ["<排序后的 payload.grant.fields>"],
      "purpose": "<payload.grant.purpose>",
      "expires_at": "<payload.grant.expires_at>"
    }
  }
  ```

  `scope` MUST 为 `{"request_id": "<payload.request_id>", "grant_id": "<payload.grant.grant_id>"}`。

- **`introduce.propose`**：

  ```json
  {
    "action": "introduce.propose",
    "session_id": "<body.session_id>",
    "channels": ["<排序后的 payload.channels>"],
    "expires_at": "<payload.expires_at>"
  }
  ```

  `scope` MUST 为 `{"channels": ["<排序后的 payload.channels>"]}`。

- **`introduce.respond`（仅 `decision=accept`）**：

  ```json
  {
    "action": "introduce.respond",
    "session_id": "<body.session_id>",
    "reply_to": "<body.reply_to>",
    "decision": "accept",
    "channels": ["<排序后的 payload.channels>"]
  }
  ```

  `scope` MUST 为 `{"channels": ["<排序后的 payload.channels>"]}`。

`decision=deny` / `decline` 不携带 `authorization` 或回执。

### 4.4 重放与跨会话保护

- 验证器 MUST 在单份 transcript 内拒绝重复出现的 `receipt_id` 或非 `null` `nonce`（报 `authorization_replayed`）。
- 回执的 `session_id`、`action`、`agent_id`、`purpose`、`fields`、`scope` 与 `subject_hash` 绑定防止把同一份有效回执挪用到其他会话、用途、字段范围或消息内容（不匹配报 `authorization_mismatch`）。
- 参考离线验证器只在单次验证内保持已见回执集合；跨多份 transcript 的全局重放防护 MUST 由部署方持久化实现（例如为 `receipt_id` 建立唯一约束）。
- 回执在 `sent_at` 时刻有效不代表其在当前墙钟时刻仍有效；验证历史 transcript 以消息声明的 `sent_at` 判断回执有效期。

## 5. 与 v0.1 语义的继承与差异

以下 v0.1 规则保持不变：11 种消息类型与 payload 字段（除 `authorization` 升级）、四态状态机、字段选择器与覆盖规则、`contact.*` 禁止通用披露、`identity.*`/`compensation.*` 与介绍动作的 `human` 要求、目的限制、撤回、过期与因果时间规则、幂等重试语义。

差异汇总：

1. 协议标识与 Intent 标识为 `a2h/0.2`（`schemas/v0.2/intent.schema.json`）。
2. 每个 transcript 行使用 `{body, sig}` 签名包装与 `prev` 哈希链；每行 MUST 为规范 JSON。
3. 授权从本地不透明 `ref` 升级为 `authorization.receipt` 可验证回执；`ref` 必须等于回执 `receipt_id`。
4. 消息签名与回执签名分别使用信任清单中 `use="message"` 与 `use="human"/"policy"` 的不同公钥。
5. transcript 是追加式唯一日志：传输层的重复投递 MUST 在追加行之前按消息 `id` 去重；否则重复行会破坏 `prev` 链。带新 `id` 的同幂等键重试仍按 v0.1 规则由回放计为重复。

## 6. 验证与错误码

### 6.1 离线验证器

`src/a2h/v02.py` 提供：

- `verify_v02(log, trust, *, trust_sha256=None)`：按行验证规范 JSON、Schema、消息签名、`prev` 链、授权回执及其绑定，并把 `body` 交给 v0.1 会话语义回放；返回机器可读摘要（`ok`、`protocol`、`sessions`、`message_count`、`duplicates`、`authorizations`、`trust_sha256`）。
- `canonical_json`、`canonical_line`、`line_digest`、`sign_row`、`append_signed_row`、`issue_authorization`、`authorization_subject`、`authorization_subject_hash`、`trust_fingerprint`、`load_trust`、`validate_v02_intent`。

CLI：

```sh
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl \
  --trust examples/v02/trust.json \
  --trust-sha256 <固定的信任清单指纹>
```

退出码：`0` 验证通过；`1` 协议/Schema/签名/授权校验失败；`2` 文件无法读取。

### 6.2 v0.2 错误码

v0.2 继承 v0.1 的错误码（`schema_invalid`、`invalid_timestamp`、`contact_requires_introduction`、`sensitive_field_requires_human`、`causal_time`、`invalid_state` 等），并新增：

| 错误码 | 含义 |
|---|---|
| `v02_invalid_format` | 非规范 JSON、浮点数/不安全整数、非法编码、缺 LF、空行、行/头格式错误 |
| `v02_invalid_signature` | 消息签名格式或 Ed25519 验证失败 |
| `v02_unknown_key` | 消息 `kid` 不在信任清单中 |
| `v02_key_use_mismatch` | 消息密钥不属于该发送方的 `message` 用途 |
| `v02_prev_mismatch` | `body.prev` 与前一行规范字节的摘要不符 |
| `v02_invalid_manifest` | 信任清单语义非法（重复 `kid`、公钥跨用途/Agent 复用、非法 PEM） |
| `trust_fingerprint_mismatch` | 传入的 `--trust-sha256` 与清单规范指纹不符 |
| `authorization_invalid_signature` | 授权回执签名验证失败 |
| `authorization_unknown_key` | 回执 `kid` 不在信任清单中 |
| `authorization_key_use_mismatch` | 回执密钥不属于发送方且用途与 `mode` 一致 |
| `authorization_mismatch` | 回执 `mode/ref/session_id/action/agent_id/purpose/fields/scope/subject_hash` 与消息不符 |
| `authorization_expired` | 消息 `sent_at` 不在回执 `[issued_at, expires_at]` 内 |
| `authorization_replayed` | 同一 transcript 内 `receipt_id` 或 `nonce` 重复 |
| `v02_invalid_key` | 签名辅助函数收到非法私钥 |

## 7. 安全边界与限制

v0.2 仍然是一个参考草案，验证通过不等于安全合规：

- **签名与回执证明什么**：证明对应私钥持有者签署了规范化的消息/回执内容，且内容满足绑定与回放检查。不证明内容真实、岗位真实、审批人真实身份、真人意愿或不存在胁迫。
- **私钥保管**：`human` 密钥 MUST 由独立于对话模型的审批进程或 Principal 控制；若同一系统用户可读所有私钥，`policy`/`human` 区分只是标签。参考模块不提供密钥管理系统。
- **时间**：`sent_at` 仍是发送方声明；v0.2 只能验证声明时间的自洽性与回执在其窗口内。生产传输绑定 MUST 补充认证时间戳/投递回执/mTLS 等机制，不能把离线验证通过当作真实发送时间证明。
- **身份与信任根**：`agent_id` 到域/法人的绑定、信任清单的首次分发与指纹核对依赖协议外渠道；没有内置 CA/PKI/DNS 验证或在线撤销。
- **明文与元数据**：transcript 不加密，金额、字段选择、消息时序与关闭原因对持有者可见；不提供元数据填充、盲路由或 E2EE。
- **重放范围**：单 transcript 内检测回执重放；跨 transcript 的全局防重放需要部署方持久化。
- **截断/分叉**：哈希链能检测中间篡改与缺行；无法离线证明末尾之后没有新行，也不自动解决并发分叉。并发写入应由单一追加者、CAS 或冲突人工处理。
- **不替代法律与公平性**：与 v0.1 相同，不验证公平性、反歧视、数据删除或监管合规。

## 8. 示例与测试

- 签名示例：[`examples/v02/`](../examples/v02/README.md)（`trust.json` + `happy-path.jsonl`，15 条消息，4 份可验证回执）。
- 测试：`tests/test_v02.py`（Schema、规范 JSON、消息签名、哈希链、信任清单、授权绑定、重放与 CLI）。
- 运行：`uv run --offline python -m unittest discover -s tests`、`uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json`。
