# 示例

所有内容均为虚构，用于说明协议规则，不对应真实岗位或候选人。`*.example` 域名、`example.com` / `example.org` 邮箱与薪资数字均为占位符或合成数据。

## 意图卡

| 文件 | 内容 | 校验方式 |
|---|---|---|
| `intents/recruiter-job.json` | 招聘方公开意图卡（`kind=job`） | 由 `a2h demo` 与测试调用 `validate_intent` |
| `intents/candidate-intent.json` | 求职者公开意图卡（`kind=candidate`） | 同上 |

## 会话 transcript

| 文件 | 消息数 | 演示场景 | 终态 / 关键状态 | 校验方式 |
|---|---|---|---|---|
| `happy-path.jsonl` | 15 | 完整路径：匹配 → 披露 → 证据 → 对话 → 双方人工同意介绍 → 联系方式 → 关闭 | `closed(other)`；2 个授权均未撤销；2 方交换邮箱 | `uv run a2h validate examples/happy-path.jsonl` |
| `minimal-path.jsonl` | 5 | 最小路径：匹配 → 对话澄清 → 关闭；0 次披露、0 次授权、0 次介绍 | `closed(mismatch)` | `uv run a2h validate examples/minimal-path.jsonl` |
| `match-decline.jsonl` | 2 | 匹配拒绝：`match.propose` → `match.respond(decline)`，不进入协商 | `closed(declined)` | `uv run a2h validate examples/match-decline.jsonl` |
| `deny-path.jsonl` | 5 | 披露拒绝：匹配接受 → `disclosure.request`（身份、期望薪酬）→ `disclosure.respond(deny)`（`too_sensitive`）→ 关闭 | `closed(other)`；请求已答复且 0 个授权 | `uv run a2h validate examples/deny-path.jsonl` |
| `revoke-path.jsonl` | 8 | 授权撤回：披露授权 → `evidence.share` → `disclosure.revoke`（`consent_withdrawn`）→ 撤回后对话确认 → 关闭 | `closed(consent_withdrawn)`；授权记录撤回时间 | `uv run a2h validate examples/revoke-path.jsonl` |
| `expired-path.jsonl` | 2 | 提议过期：`match.propose` 超过 `expires_at` 后由候选人发送 `session.close(reason_code="expired")` | `closed(expired)`；关闭消息 `sent_at` 晚于提议 `expires_at` | `uv run a2h validate examples/expired-path.jsonl` |
| `multi-session.jsonl` | 10 | 多会话 transcript：两个独立 `session_id` 交错排列；会话 A 由招聘方发起、因办公方式不匹配关闭，会话 B 由候选人发起、完成一次披露后关闭 | 2 个会话：`closed(mismatch)` 与 `closed(other)` | `uv run a2h validate examples/multi-session.jsonl` |

`happy-path.jsonl` 与其余新增示例均由 `a2h.demo` 中的确定性构建函数配合 `write_jsonl(...)` 生成，测试会比对示例文件与构建输出逐字节一致，防止漂移；`minimal-path.jsonl` 由测试回放校验。所有新增示例都可直接用 `uv run a2h validate examples/<文件名>` 一次回放并查看会话终态。

## v0.2 签名示例

| 文件 | 内容 | 校验方式 |
|---|---|---|
| [`v02/trust.json`](v02/trust.json) | 固定信任清单：两个 Agent 各含 `message` / `human` / `policy` 三把 Ed25519 公钥 | 由 `verify_v02` 加载并校验指纹 |
| [`v02/happy-path.jsonl`](v02/happy-path.jsonl) | 15 条签名的 `a2h/0.2` 消息，含 1 份 `policy` 与 3 份 `human` 授权回执 | `uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json` |

`examples/v02/` 使用一次性测试密钥生成后丢弃私钥，仅保留公钥与签名 transcript；详细说明与信任清单指纹见 [`v02/README.md`](v02/README.md)。
