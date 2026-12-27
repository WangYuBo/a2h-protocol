# 发送前披露策略与本地审批回执（参考模块）

本文说明 `src/a2h/policy.py` 与 `src/a2h/approval.py` 两个 **v0.1 参考模块**。它们对应 [`docs/roadmap.md`](roadmap.md) 的 1.2（身份与授权回执）和 1.3（发送前披露控制），以及 [`docs/protocol.md`](protocol.md) 第 6、8、9 节（字段保护、披露与介绍、授权与同意分离）。

> **边界声明**：这两个模块不改变 `a2h/0.1` 线格式，不修改 Schema、消息类型、状态机或现有校验器，也不是 M1（`a2h/0.2-m1`）的一部分。它们只提供一个本地 Agent 在发送 `disclosure.respond`、准备介绍确认或撤销授权之前可以采用的参考流程。通过本模块生成的 `authorization.ref` 在 v0.1 中仍只是**本地审计引用**，不是可转让令牌，对端无法用密码学方法验证它。

## 1. 模块目标与对应关系

| 需求 | 模块与 API | 对应规范/路线图 |
|---|---|---|
| 发送前检查披露范围，防止策略宽松或模型误判 | `policy.DisclosurePolicy`、`policy.PolicyChecker.evaluate` | roadmap 1.3；protocol §6、§9.1、§9.3 |
| 字段敏感级别与默认命名空间策略 | `policy.Sensitivity`、`DisclosurePolicy.namespace_sensitivity/default_sensitivity` | roadmap 1.3 字段敏感级别 |
| 目的相关性检查 | `DisclosurePolicy.purpose_rules`，按协议 `purpose` 枚举配置 | protocol §8.3、§9.2；roadmap 1.3 |
| 自动授权白名单 | `DisclosurePolicy.auto_approve`，只允许白名单内的非敏感字段走 `mode="policy"` | roadmap 1.3；protocol §9.1 |
| `contact` 永不走通用披露；`identity.*`/`compensation.*` 必须 `human` | 硬编码引用 `a2h.constants.CONTACT_NAMESPACE` 与 `HUMAN_ONLY_NAMESPACES`，策略配置不能覆盖 | protocol §6 协议级字段保护；threat-model 策略自动授权绕过 |
| 请求与授权的 TTL 上限及协议时间关系 | `max_request_ttl_seconds`、`max_grant_ttl_seconds`、`evaluate_grant` | protocol §3.2、§8.4；roadmap 1.3 |
| 宽通配符告警 | `PolicyDecision.warnings` 中的 `broad_wildcard`、`wildcard_selector`、`ttl_capped` 等 | protocol §6 通配选择器；roadmap 1.3 |
| 结构化生成 `disclosure.respond` | `PolicyDecision.to_disclosure_response_payload` | protocol §8.4 |
| 本地人类审批回执签发/验证 | `approval.ApprovalSigner`、`ApprovalVerifier`、`VerifiedApproval`、`generate_keypair` | roadmap 1.2；protocol §8.8、§8.9、§9.1 |
| 绑定会话/动作/目的/字段范围/期限并防重放 | 回执 payload 字段绑定、`ReceiptReplayGuard`、`nonce` | roadmap 1.2 防重放/跨会话复用 |
| 证明对话模型不能直接生成 `human` 授权 | 策略只接受 `VerifiedApproval`；原始字符串、映射、对话载荷、建议对象一律拒绝 | protocol §8.7、§9.3；threat-model 关键残余风险 4 |

## 2. 策略检查器（`a2h.policy`）

### 2.1 数据模型与 API

- `Sensitivity`：`public` / `internal` / `sensitive`。
- `DisclosurePolicy`：不可变配置对象，主要字段：
  - `purpose_rules: Mapping[str, tuple[str, ...]]`：每个协议 `purpose` 允许的字段选择器（默认覆盖四个协议枚举）。
  - `auto_approve: tuple[str, ...]`：允许 `mode="policy"` 自动授权的字段选择器白名单。
  - `namespace_sensitivity` / `default_sensitivity`：顶层命名空间敏感级别；未配置命名空间默认 `sensitive`（fail-closed）。
  - `extra_human_only_namespaces`：部署方可追加的必须 `human` 的命名空间（例如 `health`）。
  - `max_request_ttl_seconds`（默认 86400）、`max_grant_ttl_seconds`（默认 43200）。
  - `wide_wildcard_prefixes`：可把指定前缀的通配符也标记为 `broad_wildcard`。
  - `policy_ref`：写入自动授权 `authorization.ref` 的策略版本引用。
- `PolicyRequest`：`disclosure.request` 的结构化视图；可用 `PolicyRequest.from_payload(...)` 或 `PolicyRequest.from_message(message)` 构造。`from_message` 只接受 `disclosure.request` 且会调用现有 `validate_message`。
- `PolicyChecker(policy)`：
  - `evaluate(request, *, now=None, human_authorization=None, proposed_fields=None, proposed_expires_at=None) -> PolicyDecision`
  - `evaluate_grant(request, *, fields, expires_at, now=None, human_authorization=None) -> PolicyDecision`
  - `sensitivity_of(selector) -> Sensitivity`
- `PolicyDecision`：包含 `decision`（`decision` 值为 `grant` / `deny` / `requires_human`）、`reasons`、`warnings`、`suggested_fields`、`suggested_expires_at`、`authorization_mode`、`authorization_ref`、`human_required_fields`、`purpose`，以及：
  - `authorization`：`grant` 时的 `{mode, ref}`。
  - `to_disclosure_response_payload(request_id, *, grant_id=None, message=None)`：直接生成符合 `disclosure.respond` Schema 的 payload；`requires_human` 会抛出错误码 `human_authorization_required`，不会伪造 grant 或自动拒绝。
- `PolicyIssue`：`code`、`message`、可选 `field`，用于稳定的机器可读原因/告警；`PolicyDecision.reason_codes` / `warning_codes` 提供简写。

默认配置（`DisclosurePolicy()` 的参考值，可在构造时覆盖）：

- 敏感级别：`skills`、`experience`、`education`、`availability`、`preferences`、`work` → `internal`；`identity`、`compensation`、`contact` → `sensitive`；未配置命名空间默认 `sensitive`。
- `auto_approve`：`skills.*`、`experience.*`、`education.*`、`availability.*`、`preferences.*`、`work.*`（不含 `identity.*`、`compensation.*`、`contact.*`）。
- `purpose_rules`：`matching` 允许技能/经历/教育/到岗/偏好/工作/薪酬；`interview_coordination` 允许到岗/技能/经历/工作/偏好；`offer_discussion` 允许薪酬/到岗/偏好/工作；`compliance_check` 允许身份/教育/工作/到岗/薪酬。`identity.*`/`compensation.*` 即使通过目的相关性检查，也仍必须人工授权。
- `max_request_ttl_seconds=86400`、`max_grant_ttl_seconds=43200`；参考 `policy_ref="policy:reference-v0.1"`。

### 2.2 判定顺序与关键规则

评估会按以下保守顺序处理，任何拒绝都是整体拒绝（不做部分授权）：

1. **结构与协议字段保护**
   - 字段必须符合第 6 节选择器语法；根通配符 `*` / `*.*` 等非法选择器被拒绝（同时给出 `broad_wildcard` 告警，而不是静默处理）。
   - 请求字段中任意字段落入 `contact` 命名空间 → `deny`，原因 `contact_requires_introduction`；即使策略把 `contact.*` 写进 `purpose_rules` 或 `auto_approve` 也一样。
2. **目的相关性**
   - `purpose` 必须是协议枚举之一（否则 `purpose_not_allowed`）。
   - 请求字段必须被该 `purpose` 的某个 `purpose_rules` 选择器覆盖，否则 `purpose_not_relevant`。
3. **时间与 TTL**
   - 请求 `expires_at` 必须晚于 `sent_at`（`invalid_time_range`）。
   - 请求有效期不得超过 `max_request_ttl_seconds`（`ttl_exceeds_policy`）。
   - 评估时间早于 `sent_at` → `causal_time`；晚于请求 `expires_at` → `request_expired`。
   - 若在请求恰好到期时评估，已无满足 `grant.expires_at > 响应 sent_at` 且 `<= request.expires_at` 的窗口，返回 `invalid_time_range`。
4. **候选授权字段分类**
   - 若传入 `proposed_fields`（或调用 `evaluate_grant`），每个候选字段都必须被请求中某个选择器覆盖（授权子集规则，`grant_exceeds_request`），并检查 `contact`、重复、合法性。
   - `identity.*`、`compensation.*`：无论配置如何，必须 `human`（原因 `sensitive_field_requires_human`）。
   - 本地 `extra_human_only_namespaces` 或敏感级别为 `sensitive` 的字段：必须 `human`（`sensitive_field_requires_human` / `sensitive_level_requires_human`）。
   - `public` / `internal` 字段若不在 `auto_approve` 白名单中 → `deny`（`outside_auto_approve`）。
5. **人类授权来源检查**
   - 非 `None` 的 `human_authorization` 必须是 `a2h.approval.VerifiedApproval`。**字符串、dict、对话文本/载荷、模型建议、只有 `authorization_ref` 属性的伪造对象全部被拒绝**（`human_authorization_untrusted`）。
   - 即使拿到 `VerifiedApproval`，策略还会再次核对它与本次请求的绑定：动作必须是 `disclosure.respond`、`session_id` 与请求一致、`purpose` 一致、获批字段覆盖候选字段、若回执 scope 含 `request_id` 则必须一致，且回执在评估时间仍有效、`issued_at` 不晚于评估时间。
6. **建议 grant / 到期时间**
   - 自动授权（全部字段可自动批准且未提供人工授权）：`authorization_mode="policy"`，`ref=policy_ref`。
   - 需要人工且尚无回执：返回 `requires_human`，附带建议字段、建议到期时间和 `human_required_fields`；上层据此发起本地审批，不得发送 grant。
   - 有有效 `VerifiedApproval`：`authorization_mode="human"`，`ref="approval:<receipt_id>"`。
   - 建议到期时间取 `min(request.expires_at, now + max_grant_ttl_seconds)`；若有人工回执，再取 `min(..., approval.expires_at)`。被策略截短时给出 `ttl_capped`，被审批回执截短时给出 `approval_ttl_capped`。
   - `evaluate_grant` / `proposed_expires_at` 对具体授权期限做严格检查：必须晚于响应时间、不晚于请求到期、不超过策略 grant TTL、不超过审批回执到期；违反即拒绝（`invalid_time_range` / `grant_exceeds_request` / `ttl_exceeds_policy` / `human_authorization_scope_mismatch`）。
7. **通配符告警**
   - `namespace.*`（或配置的 `wide_wildcard_prefixes` 下前缀）→ `broad_wildcard`；更深层通配符（如 `experience.payments.*`）→ `wildcard_selector`。
   - 告警不阻止合法的自动授权，但不会静默消失；即使 grant 被收窄，原请求的宽通配告警仍保留。
   - 宽通配告警只是提示，不能替代对字段最小化的业务审核；`contact` 等硬规则仍由前面步骤直接拒绝。

### 2.3 策略检查示例

```python
from a2h.policy import Decision, PolicyChecker, PolicyRequest

checker = PolicyChecker()
request = PolicyRequest.from_message(disclosure_request_message)  # 已校验的 disclosure.request 信封
decision = checker.evaluate(request, now=response_sent_at)

if decision.decision is Decision.GRANT:
    # 自动授权（policy）或已验证人工授权（human）
    payload = decision.to_disclosure_response_payload("req_001", grant_id="grant_001")
elif decision.decision is Decision.REQUIRES_HUMAN:
    # 见 3.2/3.3：取得本地签名回执并验证为 VerifiedApproval 后再评估
    ...
else:  # Decision.DENY
    payload = decision.to_disclosure_response_payload("req_001")
```

如只需授权请求的一部分字段或使用更短期限，调用 `checker.evaluate_grant(request, fields=("experience.payments",), expires_at="2026-12-25T10:30:00Z", now=response_sent_at)`；上层可把返回的 `suggested_fields` / `suggested_expires_at` 直接交给 `ApprovalSigner`，或在 `requires_human` 后作为审批界面展示的最小范围。

## 3. 本地人类审批回执（`a2h.approval`）

### 3.1 回执格式与签名

回执是一个可 JSON 序列化的对象：

```json
{
  "header": {
    "alg": "EdDSA",
    "kid": "approval-default",
    "typ": "a2h-approval-receipt",
    "v": "0.1"
  },
  "payload": {
    "receipt_id": "rcpt_...",
    "session_id": "ses_...",
    "action": "disclosure.respond",
    "purpose": "matching",
    "fields": ["compensation.budget"],
    "scope": {"request_id": "req_..."},
    "issued_at": "2026-12-25T09:00:00Z",
    "expires_at": "2026-12-25T10:00:00Z",
    "approver": "principal:candidate-demo",
    "principal": "candidate:demo",
    "nonce": "optional-nonce"
  },
  "signature": "<base64url(Ed25519 签名，无填充)>"
}
```

- 使用项目已有依赖 `cryptography` 的 Ed25519。
- 签名输入为域分隔前缀 `a2h-approval-receipt/0.1\n` + 规范化 JSON（键递归升序、无空格、UTF-8、拒绝 NaN/Infinity）的 header + `.` + 同规则 payload；验签时严格重编码 base64url，拒绝填充与非规范编码。
- `receipt_id` 可在签发时自动生成（`rcpt_` + 随机十六进制），也可显式传入以便审计；取值限制为 `[A-Za-z0-9][A-Za-z0-9._:-]{0,199}`。
- payload 键集合是封闭的：必备 `receipt_id`、`session_id`、`action`、`purpose`、`fields`、`scope`、`issued_at`、`expires_at`、`approver`、`principal`；可选 `nonce`。`purpose` 对无需协议 purpose 的动作可为 `null`（如 `introduce.*`、`disclosure.revoke`）；`disclosure.respond` 必须给出协议 `purpose`。
- 动作与范围约束：
  - `disclosure.respond`：`fields` 非空、合法选择器、不允许 `contact` 命名空间；`purpose` 必须在协议枚举内；`scope.request_id` 若出现必须是非空字符串（推荐绑定）。
  - `introduce.propose` / `introduce.respond`：`fields` 必须为空；`scope.channels` 必须是非空、无重复的 `email`/`phone`/`im` 子集。
  - `disclosure.revoke`：`fields` 必须为空；`scope.grant_id` 必须是非空字符串。
- 密钥辅助：`generate_keypair()` 返回 `(private_pem, public_pem)`（PKCS#8 / SubjectPublicKeyInfo）；`load_private_key` / `load_public_key` 加载 PEM 并校验为 Ed25519。`ApprovalSigner` / `ApprovalVerifier` 也接受已加载的密钥对象。

### 3.2 API 参考

```python
from datetime import datetime, timezone
from a2h.approval import (
    ApprovalSigner, ApprovalVerifier, ReceiptReplayGuard, generate_keypair,
)

# 真实部署从受保护的本地存储/审批进程加载；测试用临时密钥。
private_pem, public_pem = generate_keypair()
signer = ApprovalSigner(private_pem, key_id="approval-default")
verifier = ApprovalVerifier(public_pem, key_id="approval-default")

receipt = signer.sign_receipt(
    receipt_id="rcpt_candidate_001",
    session_id="ses_demo_001",
    action="disclosure.respond",
    purpose="matching",
    fields=("compensation.budget",),
    scope={"request_id": "req_budget_001"},
    issued_at="2026-12-25T09:00:00Z",
    expires_at="2026-12-25T10:00:00Z",
    approver="principal:candidate-demo",
    principal="candidate:demo",
    nonce="nonce_001",
)

guard = ReceiptReplayGuard()
verified = verifier.verify_receipt(
    receipt,
    now="2026-12-25T09:05:00Z",   # 对 disclosure.respond 通常是响应 sent_at
    session_id="ses_demo_001",
    action="disclosure.respond",
    purpose="matching",
    fields=("compensation.budget",),
    scope={"request_id": "req_budget_001"},
    replay_guard=guard,
)
verified.authorization_ref          # "approval:rcpt_candidate_001"
verified.authorization()            # {"mode": "human", "ref": "approval:rcpt_candidate_001"}
```

验证依次检查：结构和 header → `key_id`（若配置了期望值）→ 签名 → payload 语义 → `issued_at`/`expires_at`（有效期包含 `expires_at`，可配置 `clock_skew_seconds`）→ 期望的 `session_id`、`action`、`purpose`、`fields`（选择器覆盖规则，支持回执用更宽选择器覆盖具体字段）、`scope`（对象递归匹配、数组按子集匹配）→ 可选重放保护。调用方必须显式传入期望的 `purpose`（无协议 purpose 的动作传 `None`）；`disclosure.respond` 必须给出期望 `fields`；`introduce.*` 与 `disclosure.revoke` 必须给出期望 `scope`，避免验证通过但未绑定实际对象。验证失败不会消费回执；全部通过后才调用 `replay_guard.consume(receipt_id, nonce)`。

### 3.3 参考“模型输出 → 策略检查 → 结构化消息”流程

1. 对话模型或上游模块可以提出“建议请求哪些字段”，但这些建议只是不可信输入，必须转换成结构化的 `disclosure.request` 并经 `validate_message` 校验；不能把模型文本当成授权。
2. `PolicyRequest.from_message(request_message)` → `PolicyChecker.evaluate(request, now=响应时间)`。
3. 若返回 `requires_human`：
   - 由独立于对话模型的本地审批流程/界面把 `request`、`decision.suggested_fields`、`decision.suggested_expires_at`、原因展示给 Principal；
   - Principal 明确同意后，审批进程用保存在本地的审批私钥（建议 `0600` 权限、与模型进程隔离）调用 `ApprovalSigner.sign_receipt(...)`；
   - 本地使用 `ApprovalVerifier.verify_receipt(...)` 验证签名、时间、会话、动作、目的、字段和 scope，得到 `VerifiedApproval`；
   - 若回执只批准请求的一部分字段，使用 `PolicyChecker.evaluate_grant(..., fields=..., expires_at=..., human_authorization=verified)` 收窄。
4. 若返回 `grant`：`decision.to_disclosure_response_payload(request_id, grant_id=...)` 生成结构化 `disclosure.respond` payload，再按信封发送。
5. 自然语言对话（`dialogue.message`）永远不会触发以上授权路径：策略模块显式拒绝非 `VerifiedApproval` 的 `human_authorization`，`PolicyRequest.from_message` 也拒绝非 `disclosure.request` 消息（`policy_invalid_request`）。`VerifiedApproval` 没有公开构造函数，只能由 `ApprovalVerifier.verify_receipt` 返回。

### 3.4 稳定错误/原因代码

`approval.py` 使用项目已有 `a2h.errors.ProtocolError`，错误码包括：

- 密钥与格式：`approval_invalid_key`、`approval_invalid_config`、`approval_invalid_format`、`approval_key_mismatch`、`approval_invalid_signature`。
- 回执语义：`approval_invalid_action`、`approval_invalid_purpose`、`approval_invalid_fields`、`approval_invalid_scope`、`contact_requires_introduction`、`invalid_time_range`、`invalid_timestamp`（来自共享时间解析器）。
- 验证上下文与绑定：`approval_invalid_context`、`approval_not_yet_valid`、`approval_expired`、`approval_session_mismatch`、`approval_action_mismatch`、`approval_purpose_mismatch`、`approval_scope_mismatch`、`approval_replayed`。

`policy.py` 的 `PolicyDecision.reasons` / `warnings` 使用 `PolicyIssue.code`，例如 `contact_requires_introduction`、`sensitive_field_requires_human`、`sensitive_level_requires_human`、`purpose_not_relevant`、`purpose_not_allowed`、`outside_auto_approve`、`ttl_exceeds_policy`、`grant_exceeds_request`、`invalid_time_range`、`human_authorization_untrusted` 等；配置错误使用 `policy_invalid`，请求输入错误使用 `policy_invalid_request`，将 `requires_human` 误用于生成响应时使用 `human_authorization_required`。

## 4. 安全边界与限制

1. **不改变 v0.1 线格式，也不是可转让令牌。** `authorization.ref` 仍是本地审计引用（例如 `approval:rcpt_...`）。接收方在 v0.1 无法验证回执签名、范围或期限；部署方必须能凭 `ref` 在本地追溯到回执、审批人/Principal、时间、范围与对象。两个模块只是让发送方更容易做到这一点，不等于协议已经支持可验证授权。
2. **私钥权限与隔离。** 审批私钥必须由独立审批流程/密钥存储持有，不应进入模型上下文、日志或仓库；文件权限建议 `0600`，生产可使用 HSM/受限进程。测试在内存或临时目录中生成临时密钥，不提交任何私钥。模块本身不提供密钥轮换、吊销或密钥目录（见 roadmap 1.2）。
3. **本地时钟与自证时间。** `ApprovalVerifier` 的 `now` 和 `PolicyChecker` 的 `now` 由调用方传入；`sent_at` 与回执时间都是本地声明。`clock_skew_seconds` 只是容忍偏差，不能证明真实时间。生产高价值场景仍需认证传输时间戳、可信时间或可信回执；不能把验证通过当作真实时间证明。
4. **不能证明真人意愿、真实自愿或不存在胁迫。** 签名只证明持有审批私钥的本地流程签发了该回执；它不能证明 Principal 真正理解内容、没有被诱导或胁迫，也不能替代审批界面透明度、可撤回入口与产品合规设计。私钥泄露或审批流程被攻陷时，回执同样可被伪造。
5. **重放保护依赖调用方。** 回执绑定 `session_id`、`action`、`purpose`、`fields`、`scope` 和可选 `nonce`，可以阻止明显的跨会话/跨目的复用；但 `ReceiptReplayGuard` 只是内存参考实现，进程重启会丢失。生产必须把 `receipt_id`/`nonce` 的唯一性持久化，并与授权使用原子提交（例如数据库唯一约束）；不传 `replay_guard` 时同一回执可被重复验证通过。
6. **策略是参考配置，不是合规结论。** 默认配置体现了保守示例（敏感字段默认 `human`、`contact` 永远拒绝、`identity.*`/`compensation.*` 永远 `human`），但部署方仍需定义自己的敏感字段清单、保留/删除策略、受保护特征规则与适用法域要求。策略配置无法替代对自由文本夹带、其他字段名泄露、审计发现和人工审核流程的治理。
7. **宽通配符告警不是内容检查。** `broad_wildcard` / `wildcard_selector` 提醒请求过宽，但仍可能在白名单允许时自动授权；最小化需要部署方持续收紧 `auto_approve`、`purpose_rules` 与 TTL，并结合审批界面和审计。
8. **执行范围有限。** 策略模块只评估结构化 `disclosure.request`；`ApprovalVerifier` 只验证本地参考回执格式，不验证回执所述内容的事实真伪，也不替代身份认证、传输安全、消息签名、数据删除或协议外合规检查。M1 的强制验签格式保持独立，不能与本模块混用。
9. **当前验证器的既有边界仍在。** v0.1 参考校验器不核对 Intent 真实性、不验证人工审批、不做真实时间与删除检查；接入这两个参考模块后，实际部署仍需按 `docs/threat-model.md` 第 5 节检查表补齐传输认证、可信时间、隔离与审计。

## 5. 验证方式

新模块不引入新依赖（使用标准库与已有 `cryptography`），测试使用标准库 `unittest` 与临时密钥：

```sh
uv run --offline python -m unittest discover -s tests -p 'test_policy.py' -v
uv run --offline python -m unittest discover -s tests -p 'test_approval.py' -v
uv run --offline python -m unittest discover -s tests
```
