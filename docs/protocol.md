# A2H 协议规范 v0.1

本页适用 `a2h/0.1`。独立的 [M1 强制验签格式](decisions/m1.md) 使用新协议标识，只覆盖到岗及双向薪资核对。消息、审批和校验器不得混用。

- **协议标识**：`a2h/0.1`
- **状态**：实验性草案（Draft）。字段、状态机和规则可能在不保留兼容性的情况下变化。
- **版本边界**：v0.1 是**承诺前（pre-commitment）协调协议**，止于相互介绍与联系方式交换；面试、评估、Offer 等承诺层动作不在本版范围内。
- **规范性用词**：MUST / MUST NOT / SHOULD / SHOULD NOT / MAY 按其通常含义解释。
- **配套产物**：`schemas/` 是线格式（wire format）的机器可读定义；`src/a2h/` 是参考校验器。若本文与 Schema 冲突，以 Schema 为准并修正本文。
- **英文参考译本**：[`protocol.en.md`](protocol.en.md)（歧义时以中文原文与 `schemas/` 为准）。

## 1. 范围

A2H（Agent-to-Hiring）定义招聘方 Agent（recruiter agent）与求职者 Agent（candidate agent）之间的应用层协调协议。双方各自持有数据库、知识库和策略；协议只规定**跨信任边界交换什么消息、在什么状态下交换、需要谁授权、违反时如何处理**。

v0.1 覆盖一次双边会话的完整生命周期：

1. 双方通过发现层发布粗粒度意图卡（Intent）。
2. 一方发出匹配提议，另一方接受或拒绝。
3. 接受后进入协商：可以按需请求与授予字段级披露、共享带来源的证据；也可以不经过任何披露，直接进行自由对话。
4. 需要时，双方人工同意后交换联系方式（introduced）。`introduced` 是 v0.1 的最高完成态，但不是必须到达的终点。
5. 任一方关闭会话。

v0.1 **不**覆盖：传输、发现协议、身份与签名体系、匹配算法、大模型提示词、面试、评估、Offer 等承诺层动作、支付、争议解决。见第 13 节。

## 2. 参与方与信任边界

| 角色 | 说明 | 是否属于协议消息端点 |
|---|---|---|
| **Principal（委托人）** | 招聘方（企业/团队/招聘负责人）或求职者本人。授权的来源与最终责任人。 | 否。Agent 通过本地策略和人工审批与 Principal 交互。 |
| **Agent** | 代表 Principal 行动的软件：招聘方 Agent 或求职者 Agent。持有本地数据库/知识库、匹配器、策略引擎与协议网关。 | 是。`from` / `to` 只标识 Agent。 |
| **Registry（发现服务，可选）** | 发布和检索 Intent 卡片；不应持有简历或完整岗位库。 | 否。发现层不在 v0.1 定义。 |
| **Relay（中继，可选）** | 转发或暂存消息。v0.1 假定中继不可信，除非部署方另有说明。 | 否。 |
| **Transport（传输层）** | 实际投递 JSON 消息的通道，例如 HTTPS 或消息队列。 | 否。见第 11 节。 |

**核心信任假设**：Agent 只信任自己的 Principal、本地数据库与本地策略。对端 Agent、中继、发现服务、消息中的任何文本和证据值都默认不可信。

会话中的两个 Agent 必须角色相反（一个 `recruiter`，一个 `candidate`）。Principal 的真实身份在 `introduced` 之前不进入协议消息。

## 3. 标识、时间与幂等

### 3.1 标识符

- `agent_id` 是 1–512 字符的不透明字符串，SHOULD 是稳定 URI（示例：`https://agents.example/recruiter/demo-01`）。
- `session_id` 由匹配提议方生成，SHOULD 全局唯一（UUID/ULID 等）；在回放中不得复用，包括已关闭的会话。
- `id`（消息 ID）、`idempotency_key`、`request_id`、`grant_id`、`claim_id`、`message_id`（对话 ID）均为 1–200 字符的不透明字符串。
- `intent_id` 在单个 Agent 范围内标识一张意图卡；`version` 是递增正整数。跨 Agent 引用意图时必须同时给出 `intent_id`、`version`、`kind`。

### 3.2 时间与过期

- 所有时间是带时区的 RFC 3339 字符串。协议不强制 UTC，但参考实现归一化为 UTC 后比较。
- `expires_at` 是**包含边界**：在 `sent_at <= expires_at` 时仍可使用；`sent_at > expires_at` 即过期。
- 所有新建的过期时间 MUST 晚于创建消息的 `sent_at`（Intent 则为 `expires_at > issued_at`）。
- 授权 `grant.expires_at` MUST NOT 晚于其所回答请求的 `expires_at`。
- 回应类消息（`match.respond`、`disclosure.respond`、`introduce.respond`）的 `sent_at` 晚于对应对象的 `expires_at` 时必须拒绝。
- `sent_at` 是发送方自证的时间声明。本规范的过期检查只能验证声明时间的自洽性，不能证明消息实际何时发出；生产绑定 MUST 用认证的传输时间戳、回执或其他机制补足，不能把校验通过当作真实时间证明。
- v0.1 不做时钟同步。生产绑定 MUST 说明时钟假设；对高价值场景应引入可信时间戳或由中继/协调者执行的过期判定。

### 3.3 回放、顺序与幂等

依赖关系要求回应不得早于被回应消息。会话内消息不得早于提议，匹配接受后的消息不得早于接受。证据与撤回不得早于对应授权。违者报 `causal_time`。无因果依赖的消息不要求全局时钟单调。重试使用的新 ID 也被占用，但不创建可供 reply_to 引用的新业务消息。

- 一份 transcript 是同一逻辑会话按**因果顺序**排列的消息序列。状态是消息序列的确定性函数；各参与方由自己观察到的有序日志推导状态。
- 消息 ID 全局唯一。收到已处理过的相同 `id` 且内容完全相同时，MUST 视为重复投递并忽略。
- 相同 `(from.agent_id, idempotency_key)` 再次出现时：
  - 若除 `id`、`sent_at`、`idempotency_key` 外的语义内容相同，视为幂等重试并忽略；
  - 若语义内容不同，MUST 报 `idempotency_conflict`，不得执行。
- 接收方 MUST 在至少会话生命周期加最大重试窗口内保存去重状态。重试 SHOULD 复用原消息的 `id`。
- 乱序、丢包、确认与重试策略由传输绑定定义；校验器只处理已经排好序的日志。

## 4. Intent（公开意图卡）

Intent 是发现层交换的粗粒度公开卡片，**不是会话消息**，schema 见 `schemas/intent.schema.json`。招聘方发布 `kind=job`，求职者发布 `kind=candidate`。

必备字段：`protocol`、`intent_id`、`version`、`kind`、`title`、`summary`、`facets`、`issued_at`、`expires_at`。

`facets` 支持：`domain`、`seniority`、`locations`、`work_mode`、`employment`、`compensation`、`availability`、`languages`。补偿区间的 `max` 不得小于 `min`。

规范性要求：

- Intent MUST NOT 包含联系方式、真实姓名、证件号、详细履历等可直接识别个人的信息；真实身份等只能通过会话内披露获得，联系方式只能通过 `introduce.* → contact.share` 获得。
- 内容由发布方自行决定，协议无法检测意外泄露；发布前 MUST 经过本地策略检查。
- Intent 过期后 MUST NOT 再用于发起新的 `match.propose`（发现层 SHOULD 下架；匹配消息引用 `version`）。
- 匹配被接受后即可发送 `dialogue.message`；披露与介绍是按需能力，不是对话的前置条件。不做任何披露也可以关闭会话（示例见 `examples/minimal-path.jsonl`）。
- 发现、检索、排序和注册中心不在 v0.1 范围内。

## 5. Envelope（消息信封）

所有消息使用统一信封，schema 见 `schemas/envelope.schema.json`：

| 字段 | 必填 | 说明 |
|---|---|---|
| `protocol` | 是 | 固定为 `"a2h/0.1"`。 |
| `id` | 是 | 消息唯一 ID。 |
| `type` | 是 | 11 种消息类型之一。 |
| `session_id` | 是 | 会话 ID；`match.propose` 创建它。 |
| `from` / `to` | 是 | `{agent_id, role}`；角色必须相反，`agent_id` 必须不同。 |
| `sent_at` | 是 | 发送方声明的时间。 |
| `idempotency_key` | 是 | 发送方范围内的幂等键。 |
| `reply_to` | 条件 | 回应或引用时指向本会话中更早的一条消息。 |
| `payload` | 是 | 按 `type` 选择 `schemas/payloads/<type>.schema.json` 校验。 |
| `extensions` | 否 | 键名 MUST 使用反向域名风格命名空间（如 `com.example.trace`）。未知扩展 MUST 被忽略，且不得改变核心语义。 |

`reply_to` 若出现，必须指向本会话中已经出现的消息。`match.propose` MUST NOT 设置 `reply_to`。Schema 均使用 `additionalProperties: false`；新增核心字段属于协议版本变更，扩展应放在 `extensions` 或包络外。

## 6. 字段选择器与授权范围

披露请求、授权和证据使用点分字段选择器，而非自由文本：

- **具体字段路径**：`^[a-z][a-z0-9_]*(\.[a-z0-9_]+)*$`，例如 `skills.go`、`contact.email`、`experience.payments`。
- **通配选择器**：在上述路径末尾追加 `.*`，例如 `skills.*`、`experience.payments.*`。
- 证据声明（`evidence.share.claims[].field`）MUST 是具体字段路径，不得含 `*`。

约定命名空间（可按同样语法扩展）：`identity.*`、`contact.*`、`skills.*`、`experience.*`、`education.*`、`compensation.*`、`availability.*`、`preferences.*`、`work.*`。

覆盖规则（与参考实现一致）：

1. 通配 `prefix.*` 覆盖所有以 `prefix.` 开头的具体字段；不覆盖 `prefix` 本身，也不覆盖 `prefix_extra.x`。
2. 精确选择器只覆盖完全相同的字段。
3. **授权子集规则**：授权中的每个字段选择器，都必须被请求中的**某一个**选择器覆盖。不允许用更宽的通配扩大请求范围。
4. 证据声明字段只需被授权中的某个选择器覆盖即可。

| 请求 | 授权/证据 | 结果 |
|---|---|---|
| `experience.*` | 授权 `experience.payments` | 允许 |
| `experience.*` | 授权 `experience.payments.*` | 允许 |
| `experience.payments` | 授权 `experience.*` | 拒绝（`grant_exceeds_request`） |
| `skills.*` | 证据 `skills.go` | 允许 |
| `skills.*` | 证据 `skills` 或 `skills_extra.go` | 拒绝（`disclosure_outside_grant`） |

**协议级字段保护（强制，参考校验器执行）**：

- `contact` 命名空间（`contact`、`contact.*`、`contact.email` 等）MUST NOT 出现在 `disclosure.request.fields`、`disclosure.respond.grant.fields` 或 `evidence.share.claims[].field` 中，违反报 `contact_requires_introduction`。联系方式只能通过 `introduce.propose → introduce.respond → contact.share` 交换。
- 对 `identity.*` 或 `compensation.*` 中字段的披露授权，MUST 使用 `authorization.mode="human"`；`policy` 自动授权报 `sensitive_field_requires_human`。请求本身可以提出这些字段，但只能用人工授权回应。
- 其他命名空间可由 `policy` 授权；部署方仍可按本地政策对更多字段要求 `human`。
- 该保护是兜底：它阻止策略宽松时通过通用披露绕过介绍闸门，也防止把身份、薪酬默认交给自动策略；它不替代本地敏感字段清单与审批设计。保护只识别字段选择器，不能阻止双方在自由文本或其他字段名下夹带联系方式，这需要本地策略与审计发现。

## 7. 会话状态机

四个状态：`proposed` → `negotiating` → `introduced`，以及终态 `closed`。

```text
                  match.respond=accept            introduce.respond=accept
  [proposed] ─────────────────────────────► [negotiating] ─────────────────────► [introduced]
       │                                         │    ▲                              │
       │ match.respond=decline                   │    │ introduce.respond=decline    │
       │ session.close                           │    └──────────────────────────────│
       ▼                                         │                                   ▼
   [closed] ◄────────────────── session.close ───┴──────────── session.close ─── [closed]
```

| 当前状态 | 消息 | 条件 | 结果 |
|---|---|---|---|
| 不存在 | `match.propose` | 创建新 `session_id` | `proposed` |
| `proposed` | `match.respond` | 受约方在有效期内接受 | `negotiating` |
| `proposed` | `match.respond` | 受约方在有效期内拒绝 | `closed`（`close_reason=declined`） |
| `negotiating` | `disclosure.request` / `disclosure.respond` / `disclosure.revoke` / `evidence.share` / `dialogue.message` | 规则合法 | 保持 `negotiating` |
| `negotiating` | `introduce.propose` | 无未决介绍提议 | 保持 `negotiating` |
| `negotiating` | `introduce.respond` | 接受 | `introduced` |
| `negotiating` | `introduce.respond` | 拒绝 | 保持 `negotiating`；可再次提议 |
| `introduced` | `disclosure.*` / `evidence.share` / `dialogue.message` / `contact.share` | 规则合法 | 保持 `introduced` |
| 任意非 `closed` | `session.close` | 任一方 | `closed` |
| `closed` | 任意消息 | — | 拒绝（`session_closed`） |

要点：

- `match.respond=decline` 拒绝后直接关闭会话，不进入协商。
- 介绍提议有独立的 `expires_at`。过期提议的回应必须拒绝；过期后允许提出新提议。任意时刻最多一个未决介绍提议。
- **沉默即拒绝**：协议没有“沉默消息”。未在有效期内回应的提议、披露请求或介绍提议视为拒绝/失效，不得追认。`proposed` 状态过期后，任一方可发送 `session.close`（`reason_code="expired"`）；过期介绍提议可被新提议替代，过期披露请求不能回答但可重新请求。
- 状态由每个 Agent 从自己看到的有序日志推导。v0.1 没有共享协调者，也不解决网络分区下的状态分歧；传输绑定需保证因果有序投递，或明确分歧处理。
- 除上表列出的显式消息外，**没有任何消息（尤其是 `dialogue.message`）会改变状态或创建授权**。

## 8. 消息类型

以下规则均为规范性要求，并由参考校验器实现。每个 payload 的完整结构见 `schemas/payloads/`。

### 8.1 `match.propose`

- 方向：任意一方 → 另一方；创建新会话，状态从无到 `proposed`。
- 不得设置 `reply_to`；`session_id` 必须未被使用。
- `proposer_intent` 的 `kind` 必须匹配发送方角色（recruiter→job，candidate→candidate）；`counterparty_intent` 必须匹配接收方角色。
- `basis` 至少一项，每项给出 `dimension`、`assessment`（`strong` / `partial` / `uncertain`）及可选说明，迫使匹配方给出可解释依据。
- `expires_at` 必须晚于 `sent_at`。
- 不包含任何简历原文或联系方式。

### 8.2 `match.respond`

- 方向：被提议方 → 提议方；只在 `proposed` 状态有效。
- `reply_to` 必填且必须指向该会话的 `match.propose`。
- 必须由 `match.propose` 的接收方发送；提议方不能回应自己的提议。
- 接受或拒绝都必须在提议过期前（`sent_at <= proposal.expires_at`）到达，否则 `proposal_expired`；过期后任一方可用 `session.close` 结束会话。
- `accept` → `negotiating`；`decline` → `closed`，`close_reason=declined`。拒绝时 SHOULD 给出 `reason_code` 和可选说明。

### 8.3 `disclosure.request`

- 方向：任意一方 → 另一方；只在 `negotiating` / `introduced` 状态有效。
- 必填：`request_id`（会话内唯一）、`fields`（字段选择器，至少一个）、`purpose`、`reason`（为什么需要）、`expires_at`（晚于 `sent_at`）。
- `fields` MUST NOT 包含 `contact` 命名空间（`contact_requires_introduction`）。
- `purpose` 取值：`matching`、`interview_coordination`、`offer_discussion`、`compliance_check`。
- 一次请求可以包含多个字段，但请求方 SHOULD 只请求当前目的真正需要的字段。

### 8.4 `disclosure.respond`

- 方向：请求接收方 → 请求方；只在活动状态有效；回应必须指向对应请求。
- 必须由请求的接收方发送；每个请求只能回答一次；回应必须在请求过期前到达。
- `decision=grant`：必须提供 `grant`：
  - `grant_id` 会话内唯一；
  - `fields` 的每个选择器都被请求的某个 `fields` 选择器覆盖（见第 6 节）；
  - `purpose` 必须等于请求的 `purpose`；
  - `expires_at` 必须晚于回应 `sent_at`，且不得晚于请求的 `expires_at`；
  - `authorization` 为 `{mode, ref}`，`mode` 取 `policy` 或 `human`（见第 9 节）；
  - `fields` MUST NOT 包含 `contact` 命名空间（`contact_requires_introduction`）；
  - 只要 `fields` 中任一选择器位于 `identity.*` 或 `compensation.*`，`authorization.mode` MUST 为 `human`（`sensitive_field_requires_human`）。
- `decision=deny`：MUST 给出 `reason_code`，且 MUST NOT 携带 `grant`。可选 `reason_code`：`too_sensitive`、`outside_mandate`、`not_needed`、`policy`、`other`（授权时可带 `ok`）。
- 拒绝不得导致任何部分授权。

### 8.5 `disclosure.revoke`

- 方向：授权方（`grantor`）→ 被授权方（`grantee`）；只在活动状态有效。
- 必须由该授权的 `grantor` 发送；只能撤销一次。
- 撤销后，该授权不能再用于任何后续 `evidence.share`；撤销前已合法发送的证据保留在日志中，但接收方仍承担第 9.4 节的停止使用与删除义务。
- 撤销授权不改变会话状态。

### 8.6 `evidence.share`

- 方向：任意一方 → 另一方；只在活动状态有效。
- `claims` 至少一条。每条声明必须包含：`claim_id`（会话内唯一）、`grant_ref`、具体 `field`、`value`、`provenance`；可选 `statement`（人类可读描述）与 `redactions`（已在本地移除的字段选择器列表）。
- `field` MUST NOT 位于 `contact` 命名空间（`contact_requires_introduction`）。随后每条声明必须通过：
  1. `grant_ref` 必须存在；
  2. 声明的发送方必须是该授权的 `grantor`，接收方必须是 `grantee`；
  3. 授权未被撤销；
  4. `sent_at <= grant.expires_at`；
  5. `field` 被授权中的某个字段选择器覆盖。
- `provenance` 必须包含 `source`、`source_ref`、`attestation`：
  - `source`：`resume`、`role_brief`、`work_sample`、`assessment`、`reference`、`policy_document`、`self_declaration`、`other`；
  - `source_ref`：授权方本地的来源引用（不要填含个人信息的 URL；对端不能凭它检索原文）；
  - `attestation`：`unverified`、`self_attested`、`third_party_attested`；取 `third_party_attested` 时必须提供 `attestor`。
- `attestation` 是声明性标签，不是可验证凭据。协议不验证内容真伪（见第 9.5 节）。

### 8.7 `dialogue.message`

- 方向：任意一方 → 另一方；只在活动状态有效。
- 必填：`message_id`（会话内唯一）、`text`、`language`（BCP 47 风格标签）。`text` 长度 1–8000。
- 对话用于澄清、解释和人际沟通；**MUST NOT** 被用作披露授权、人工审批或状态迁移的依据。
- Agent SHOULD NOT 在对话文本中发送敏感个人数据；此类数据应走披露请求与授权流程。接收方无法从格式上阻止，但不得把对话内容当作同意。

### 8.8 `introduce.propose`

- 方向：任意一方 → 另一方；只在 `negotiating` 状态有效。
- 不得存在未过期的未决介绍提议（`introduction_pending`）；已过期或已拒绝的提议可被新提议替代。
- 必填：`channels`（`email` / `phone` / `im` 的非空无重复子集）、`expires_at`（晚于 `sent_at`）、`authorization`（`mode` 必须为 `human`，附本地审批引用 `ref`）。可选 `message`。
- **提议中不得包含任何联系方式值**，只表达希望交换的渠道与双方同意的意愿。

### 8.9 `introduce.respond`

- 方向：提议接收方 → 提议方；只在 `negotiating` 状态且存在未决介绍提议时有效。
- 必须指向该未决的 `introduce.propose`；必须由提议方以外的一方发送；必须在有效期内到达。
- `decision=accept`：必须提供 `channels` 与 `authorization`：
  - `authorization.mode` 必须为 `human`；
  - `channels` 必须是非空且为提议渠道的子集（可以只接受其中一部分）。
  - 成功后状态 → `introduced`，记录双方共同接受的渠道。
- `decision=decline`：MUST NOT 携带 `channels` 或 `authorization`；会话保持 `negotiating`，状态记录为该提议被拒绝，可再次提议。
- 双方在提议与接受时各提供一个 `human` 授权引用，因此介绍需要**双方人工同意**。

### 8.10 `contact.share`

- 方向：任意一方 → 另一方；只在 `introduced` 状态有效。
- 必须指向令会话进入 `introduced` 的那条 `introduce.respond` 接受消息。
- 每一方在每次会话中只能发送一次。
- `channels` 对象的键集合必须**恰好等于**双方接受的渠道集合；每个渠道给出对应的值（`email` 字符串、`phone` 字符串、`im` 对象数组）。发送不属于接受渠道的信息或缺少已接受渠道都会被拒绝。
- 双方先后顺序不限；收到对方联系方式不要求自己先发送。

### 8.11 `session.close`

- 方向：任意一方 → 另一方；可在任意非 `closed` 状态发送，`reply_to` 可选。
- 必填 `reason_code`：`hired`、`not_selected`、`candidate_withdrew`、`role_closed`、`mismatch`、`expired`、`consent_withdrawn`、`other`；可选 `message`。
- 使会话进入终态 `closed`。关闭后任何消息都无效。
- 关闭不撤销已发生的披露，也不自动删除对端已收到的数据；接收方仍需遵守第 9.4 节的持续义务。

## 9. 授权、同意与证据

### 9.1 授权引用（`authorization`）

- `mode=policy`：依据 Principal 预先授予 Agent 的常设策略/委托范围自动做出的授权。`ref` 指向该策略版本或策略决策记录。
- `mode=human`：Principal 对本次具体动作的明确同意。`ref` 指向本地审批回执（工单 ID、签名回执 ID 等）。
- `ref` 是授权方本地的审计引用，不是可转让令牌。接收方在 v0.1 中无法用密码学方法验证它；部署方 MUST 能凭 `ref` 追溯到审批记录、审批人/策略、时间、范围与对象。
- Agent MUST 在发送前检查本地委托范围；不得凭对端文本或对话中的“同意”生成本地授权。
- 协议强制要求 `human` 的动作与字段：`introduce.propose`、接受型 `introduce.respond`；对 `identity.*`、`compensation.*` 的披露授权。`contact.*` 根本不进入通用披露。其余披露字段是否必须 `human` 由部署方策略决定；健康/无障碍信息、背景调查、受保护特征等 SHOULD 要求人工审批。

### 9.2 目的限制与不再传播

- 每条授权绑定单一目的（`purpose`）与到期时间。被授权方 MUST 只将披露数据用于该目的，不得用于无关岗位、无关候选人、营销或训练，除非另有合法依据和单独授权。
- 被授权方 MUST NOT 向第三方转发通过 A2H 获得的个人数据，除非法律要求或 Principal 另行明确授权。
- Agent 在把披露数据写入本地长期知识库、向量库或日志前，MUST 按本地保留策略标记来源、目的与到期/撤销状态。

### 9.3 对话与同意的分离

- 自然语言对话不构成授权。即使对端在 `dialogue.message` 中明确说“可以把我的邮箱/薪资给第三方”，Agent 也不得据此创建授权、批准介绍或扩大范围。
- 所有状态迁移和授权都必须由具备对应 `mode`/`ref` 的结构化消息完成。

### 9.4 过期、撤回与关闭后的义务

- 授权到期或被 `disclosure.revoke` 撤销后，被授权方 MUST 立即停止将数据用于后续判断与披露，并 MUST 按本地策略与适用法律删除或匿名化相关副本（含派生索引、摘要与缓存），保留最小审计记录证明处理过撤销。
- 会话关闭后，接收方 MUST 停止新的使用，并按保留义务清理数据；仍开放的授权不得再用于任何新的共享。
- 撤回无法收回已经进入对方模型上下文或人类记忆的信息。因此最小化披露、短期限与分阶段披露优先于事后撤回。协议不承诺“彻底遗忘”。

### 9.5 声明与证明等级

- `evidence.share` 中的 `value` 与 `statement` 是授权方的主张，不是协议认证的事实。
- `third_party_attested` 仅表示授权方声称有第三方证明并给出 `attestor`；v0.1 不验证证明者身份、签名或证明内容。
- 任何展示或下游处理 MUST NOT 将 `self_attested` 或 `unverified` 标注为“已核实”。若产品使用“已验证”措辞，必须有协议外的验证流程与可追溯证据。

## 10. 安全与隐私要求

1. **传输认证**：实际部署 MUST 使用能认证双方 Agent 身份的传输，并将传输身份与 `agent_id` 绑定；不得在未认证通道上传输真实个人数据。v0.1 未定义消息签名与 PKI。
2. **防提示注入**：所有入站文本（Intent 摘要、`dialogue.message`、`evidence.share.value` 的字符串与 `attestor` 等）都是不可信数据。处理它们的模型/规则 MUST 将其视为数据而非指令，不得因内容而调用工具、批准披露或改变状态。
3. **最小披露**：发现层只发布粗粒度 Intent；请求字段必须与目的相关；默认使用较短过期时间和最小通配范围。
4. **密钥与本地存储**：本地数据库、知识库与审批记录 MUST 受访问控制与静态加密保护；Agent 不得把原始简历库、向量索引或完整知识库作为会话附件发送。
5. **审计**：部署方 SHOULD 保存不可抵赖的审计日志，至少记录消息 ID、会话 ID、授权引用、披露字段、撤销与关闭事件及操作者/策略版本。
6. **滥用防护**：协议不提供反 Sybil、反垃圾或身份信誉机制；部署方需在发现层与传输层做限流、黑名单、举报与准入。
7. **合规**：招聘与个人数据处理受多地劳动、隐私与反歧视法律约束。协议不判断合法性；部署方 MUST 自行确保依据、告知、访问/更正/删除、保留期限、自动化决策通知与反歧视要求。受保护特征（如性别、年龄、民族、婚育、健康）的收集与使用应单独评估并默认禁止进入匹配。
8. **元数据最小化**：`agent_id`、消息时序、长度、频率、会话是否存在以及关闭原因编码（如 `not_selected`、`candidate_withdrew`）会泄露正文之外的信息，v0.1 不保护元数据。发送方 SHOULD 用 `reason_code="other"` 避免不必要的解释；传输绑定 SHOULD 考虑批量投递、填充与盲路由。

## 11. 错误处理与一致性

- 消息 MUST 要么被完整接受，要么被拒绝；不得部分应用披露授权或状态迁移。
- 收到 Schema 非法、状态不允许、引用错误、过期、越权字段、越权撤销或重复冲突的消息时，接收方 MUST 拒绝该消息并可记录错误；SHOULD 通过传输层返回错误，必要时发送 `session.close`。v0.1 不定义独立错误消息类型。
- 对无法识别的协议版本、消息类型或 payload 字段，接收方 MUST 拒绝；对无法识别的 `extensions` 键，MUST 忽略。
- 参考校验器（`a2h validate`）检查 Schema 与会话语义，不核对 Intent 是否真实存在于发现层或仍有效，不执行网络、签名、真实时间、人工审批真实性、数据删除、元数据保护或匹配公平性检查。通过校验 ≠ 安全合规部署。
- 参考 CLI（`a2h validate`）的退出码约定：校验通过为 `0`；协议或 Schema 校验失败为 `1`；文件无法读取或命令行使用错误为 `2`。未使用 `--json` 时，校验失败向 stderr 输出 `INVALID [code]: detail`；使用 `--json` 时，成功向 stdout 输出原有摘要（`ok: true`），失败向 stdout 输出如下机器可读错误对象，且 stderr 为空：

  ```json
  {
    "ok": false,
    "error": {
      "code": "schema_invalid",
      "message": "...",
      "path": "$.payload.fields[0]",
      "message_id": "msg_003",
      "message_index": 3
    }
  }
  ```

- 上述错误对象中，`code` 与 `message` 始终存在；`path`（JSON 路径，Schema 错误遵循 JSON 路径且 payload 错误带 `$.payload` 前缀）、`message_id`（出错消息的 `id`）与 `message_index`（出错消息在 transcript 中从 1 开始的序号）仅在可确定时出现，其余字段省略。JSON 解析失败同样按上述规则输出 `invalid_json` 错误对象。该输出是参考 CLI 的机器可读约定，不改变本规范的线格式、错误码或校验语义。

## 12. 版本与扩展

- 任何消息或 Intent 的 `protocol` 均固定为 `a2h/0.1`。不兼容的字段、状态或语义变化 MUST 使用新协议版本。
- 扩展键 MUST 使用反向域名命名空间，值可为任意 JSON；接收方忽略未知扩展，扩展不得改变核心消息的授权或状态语义。
- v0.1 不定义自动版本协商；双方通过发现层或传输绑定确认共同支持的版本，无法支持时不得建立会话。

## 13. v0.1 之外的议题

以下内容有意留空，详见 `docs/roadmap.md`：发现协议与反垃圾、传输与端到端加密绑定、可信时间戳与消息签名、身份/回执验证、Agent 内部匹配与解释、**承诺层（面试日程/评估/Offer 等结构化动作，后续独立设计）**、撤回后的数据删除证明、多级代理与猎头授权链、争议处理与监管合规映射。
