# 示例

所有内容均为虚构，用于说明协议规则，不对应真实岗位或候选人。

| 文件 | 内容 | 校验方式 |
|---|---|---|
| `intents/recruiter-job.json` | 招聘方公开意图卡（`kind=job`） | 由 `a2h demo` 与测试调用 `validate_intent` |
| `intents/candidate-intent.json` | 求职者公开意图卡（`kind=candidate`） | 同上 |
| `happy-path.jsonl` | 15 条消息的完整路径：匹配 → 披露 → 证据 → 对话 → 双方人工同意介绍 → 联系方式 → 关闭 | `uv run a2h validate examples/happy-path.jsonl` |
| `minimal-path.jsonl` | 5 条消息的最小路径：匹配 → 对话澄清 → 关闭；0 次披露、0 次授权、0 次介绍 | `uv run a2h validate examples/minimal-path.jsonl` |

`happy-path.jsonl` 由 `uv run a2h demo --jsonl` 生成，测试会比对二者完全一致；`minimal-path.jsonl` 由测试回放校验。两个示例里 `*.example` 域名与 `example.com` / `example.org` 邮箱均为占位符。
