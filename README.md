# A2H · Agent-to-Hiring Protocol

[中文](README.md) | [English](README.en.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [日本語](README.ja.md)

> 让企业和求职者直接、快速地找到适合彼此的工作关系。双方自己决定筛选条件和披露范围，保留可携带的数据与退出权。协议不依赖单一招聘平台，不要求购买曝光、解锁联系方式或支付撮合抽成。

## 先试一次双方直连

[**M1 操作指南**](docs/m1.md) · [协议决策](docs/decisions/m1.md) · [联合验收](docs/reviews/m1.md)

使用 Node.js 24，在仓库根目录执行以下命令。无须账号、联网服务或模型密钥。

```sh
npm run demo
npm run candidate -- --help
npm run recruiter -- --help
```

两个独立 TypeScript 端点先核对到岗要求，再由招聘方先报价。求职者本地判断预算是否合适，自己决定是否披露期望区间。演示使用虚构数据和模拟审批。独立审批 CLI 需要交互确认。Python 另提供只读验签。

M1 使用独立的 `a2h/0.2-m1` 实验格式，覆盖双向薪资核对。完整的 **`a2h/0.2`** 草案（[规范](docs/protocol-v0.2.md)、[签名示例](examples/v02/README.md)）在 v0.1 承诺前语义之上加入签名 transcript、固定信任清单与可验证授权回执：

```sh
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

以下内容介绍 v0.1 基础语义。

**状态：v0.2 实验性草案（`a2h/0.2`）与 v0.1 基础规范并存。** v0.2 在 v0.1 的承诺前会话语义上加入 Ed25519 消息签名、`prev` 哈希链、固定信任清单、`policy`/`human` 密钥分离的可验证授权回执与重放检测；仍止于“相互介绍”，面试、评估、Offer 等高承诺动作留待后续承诺层。代码托管于 [GitHub](https://github.com/WangYuBo/a2h-protocol)。用「元反空」重审后的结论与改动见 [`docs/meta-review.md`](docs/meta-review.md)。

## 为什么需要这个协议

招聘双方各自已经有（或即将有）自己的 Agent、数据库和知识库。问题不是"能不能发消息"，而是：

- **简历和岗位细节不该为了匹配而整库交换。** 匹配可以在各自本地完成，只交换最小必要的结论与证据。
- **"自由通信"会绕过人的决定。** 哪些信息能给、联系方式何时交换，必须由明确授权和可撤回的披露约束。
- **对话不等于承诺。** 聊天里说"可以发邮箱"不能被 Agent 当成授权；关键动作必须留下可审计的同意记录。
- **双方没有天然信任。** 需要可回放的消息序列、幂等重试、字段级授权范围和过期时间，而不是一张自由文本卡片。

A2H 把协议设计在应用层：不规定用哪个模型、数据库、向量库或简历格式，只规定**谁在什么条件下可以说什么、披露什么、做什么**。

## 架构

```text
        招聘方（本地数据域）                         求职方（本地数据域）
 ┌──────────────────────────────┐          ┌──────────────────────────────┐
 │ 招聘数据库 · 岗位/团队知识库  │          │ 简历数据库 · 经历/偏好知识库  │
 │            ▼                 │          │            ▼                 │
 │     招聘方 Agent             │          │       求职方 Agent           │
 │  匹配 · 策略 · 人工审批       │          │  匹配 · 策略 · 人工审批       │
 └──────────────┬───────────────┘          └──────────────┬───────────────┘
                │            A2H 消息（传输无关）          │
                └──────────────────► ◄───────────────────┘
                    发现 → 匹配提议 → 协商 → 受控披露
                    → 沟通 → 双方人工同意后介绍 → 关闭
```

数据库和知识库始终留在各自一侧。公开可见的只是粗粒度的 **Intent（意图卡）**；字段级数据通过 `disclosure.request → disclosure.respond → evidence.share` 分阶段流动。披露与介绍都按需触发：匹配被接受后即可直接对话，不必先交换任何简历字段。

## v0.1 在承诺阶梯上的位置

| 层级 | 协议载体 | 人工门槛（v0.1） |
|---|---|---|
| 关注 | Intent（发现层，协议外） | 本地策略检查 PII |
| 匹配 | `match.propose` / `match.respond` | 可自动 |
| 披露 | `disclosure.*` / `evidence.share` | `identity.*`、`compensation.*` 必须 `human`；`contact.*` 禁止进入 |
| 介绍 | `introduce.*` / `contact.share` | 双方 `human` |
| 承诺 | 面试、评估、Offer…… | 未定义，留给后续承诺层 |

## 核心设计决定

| 决定 | 含义 |
|---|---|
| 数据不出域 | 协议消息里不传整份简历、岗位库或索引；只传结论、结构化声明和本地来源引用。 |
| 先匹配，再披露 | `match.respond=accept` 之后才有协商会话；披露必须逐字段、按目的、带期限地授权，也可以完全不用披露。 |
| 授权分两级 | `policy`（常设策略自动授权）与 `human`（人工审批回执）。`identity.*`、`compensation.*` 授权必须 `human`。 |
| 联系方式单列闸门 | `contact.*` 不能通过通用披露请求或授权获得，只能走 `introduce.propose → introduce.respond → contact.share`，且介绍必须双方 `human`。 |
| 对话不是授权 | `dialogue.message` 永远不改变授权或会话状态；一切状态变化走显式消息。 |
| 沉默即拒绝 | 提议、披露请求、介绍提议过期即失效，不能被追认；过期后只能关闭会话或重新提议。 |
| 可撤回 | 披露授权可随时 `disclosure.revoke`；关闭会话后不得再披露。 |
| 声明不等于事实 | 每条证据自带来源与证明等级；协议本身不"验证"任何简历内容。 |
| 可回放 | 参考校验器按因果顺序回放消息，检查状态机、回执引用、授权范围和过期时间。 |

## 快速开始

需要 Python 3.12+ 和 [uv](https://docs.astral.sh/uv/)。

```sh
uv sync
uv run a2h demo
uv run a2h validate examples/happy-path.jsonl
uv run a2h validate examples/minimal-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
uv run --offline python -m unittest discover -s tests -v
```

`a2h demo --jsonl` 会输出内置示例会话的 JSON Lines，`examples/happy-path.jsonl` 由它生成。`examples/minimal-path.jsonl` 展示不经过任何披露与介绍的最小路径（匹配 → 对话 → 关闭）。`a2h validate <file.jsonl> --json` 输出机器可读的会话摘要。退出码：`0` 通过，`1` 协议或消息格式错误，`2` 文件或使用错误。

## 让 Agent 安装并处理 issue

把 [`AGENTS.md`](AGENTS.md) 第 7、8 节的 prompt 模板交给 Claude Code、Codex 等 coding agent，替换 `<ISSUE_NUMBER>` 与 `<BRANCH>` 后，Agent 即可完成克隆、依赖安装、基线验收，并按指定 GitHub issue 的要求修改代码、补充测试与汇报结果。

## 仓库结构

| 路径 | 内容 |
|---|---|
| [`AGENTS.md`](AGENTS.md) | 通用 Agent 入口：安装、必读文档、基线验收、修改约定与可复制 prompt 模板。英文/法文/德文/日文版见文首语言切换。 |
| [`docs/protocol.md`](docs/protocol.md) | v0.1 规范正文：对象、消息、状态机、授权、安全要求。英文参考译本见 [`docs/protocol.en.md`](docs/protocol.en.md)。 |
| [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md) | v0.2 草案：签名 transcript、固定信任清单、可验证授权回执、错误码与限制。 |
| [`docs/architecture.md`](docs/architecture.md) | 架构、部署形态（直连/中继/便携）与一次完整会话的时序。 |
| [`docs/meta-review.md`](docs/meta-review.md) | 用「元反空」重审后的定位纠偏、漏洞修复与边界。 |
| [`docs/threat-model.md`](docs/threat-model.md) | 威胁模型：哪些问题 v0.1 已处理，哪些只是路线图。 |
| [`docs/roadmap.md`](docs/roadmap.md) | 完整路线图：已完成项、下一步工程任务与待拍板的开放问题。 |
| [`docs/policy-and-approval.md`](docs/policy-and-approval.md) | 发送前披露策略检查器与本地审批回执参考模块的 API 与边界。 |
| [`docs/transport-simulator.md`](docs/transport-simulator.md) | 内存/HTTP 传输绑定模拟器的 API、语义与边界（不是生产传输绑定）。 |
| [`docs/research/2026-12-agent-protocols.md`](docs/research/2026-12-agent-protocols.md) | 2026-12 Agent 间协议调研：A2A/MCP/AP2/UCP 等选型与对 A2H 的建议（含工作流原始产物）。 |
| [`docs/research/2026-12-recruiting-agent-ecosystem.md`](docs/research/2026-12-recruiting-agent-ecosystem.md) | 2026-12 招聘 Agent 生态调研：Kitso Handshake、OJCP、HR Open Standards 与 ATS MCP 接入。 |
| [`schemas/`](schemas/) | JSON Schema 2020-12：v0.1 的 `envelope`、`intent` 与 11 种 payload；`v0.2/` 下的签名行、信任清单、回执与 v0.2 payload。 |
| [`src/a2h/`](src/a2h/) | 参考实现：Schema 校验、会话回放校验器、CLI、示例生成、策略检查器、审批回执、传输模拟器与 v0.2 签名/回执验证（`v02.py`）。 |
| [`examples/`](examples/) | 虚构的意图卡、v0.1 多场景 transcript，以及签名示例 [`examples/v02/`](examples/v02/README.md)。 |
| [`conformance/`](conformance/) | M1 的跨实现保留用例，以及 v0.1 的机器可读结构与语义测试向量（[`v01/vectors.json`](conformance/v01/vectors.json)）。 |
| [`tests/`](tests/) | 单元测试、测试向量回放、确定性模糊测试，以及策略、审批与传输测试。 |

## v0.1 边界

**已定义**：意图卡；11 种消息（匹配提议/应答、披露请求/授权/拒绝/撤回、证据共享、对话、介绍提议/应答、联系方式共享、关闭会话）；四态会话机（`proposed → negotiating → introduced → closed`）；字段选择器与授权范围；`contact.*` 禁止通用披露、`identity.*`/`compensation.*` 必须人工授权；参考校验器。v0.1 是**承诺前**协议，完成态可以停在 `closed`，也可以停在 `introduced` 交给线下或后续承诺层。

**未定义**：面试、评估、Offer 等**承诺层**动作（后续独立设计）；Agent 发现与注册中心、传输层与端到端加密、签名与身份认证、人工审批的界面与凭据验证、匹配排序算法、多级代理（猎头/外包）、争议处理与合规流程。这些是有意留给后续版本或传输绑定解决的问题，见 [`docs/roadmap.md`](docs/roadmap.md)。

## 路线图

完整路线图与开放问题见 [`docs/roadmap.md`](docs/roadmap.md)。

- **已完成（M1）**：双方直连的离线工作条件核对，见 [M1 操作指南](docs/m1.md)。
- **已完成（v0.1 工程）**：JSON Schema 测试向量与确定性模糊测试；多场景完整示例（匹配拒绝、披露拒绝、撤回、过期、多会话）；机器可读错误对象；传输绑定模拟器；发送前策略检查器与审批回执参考模块；英文版规范（[`docs/protocol.en.md`](docs/protocol.en.md)）。
- **已完成（v0.2 草案）**：`a2h/0.2` 签名 transcript 与 `prev` 哈希链、固定信任清单（`message`/`human`/`policy` 密钥分离）、可验证授权回执（范围/目的/主体哈希/时效绑定、回执与 nonce 重放检测）、离线验证器与 `a2h verify-v02`、签名示例与测试。详见 [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)。
- **下一阶段（已定方向）**：实现可接入真实 ATS/简历库的运行时；首个传输绑定优先 TypeScript（Rust 作为可选实现）；不锁定单一生态，通过适配层对接 A2A/MCP/OJCP 与 ATS 厂商 MCP/API。生态调研见 [`docs/research/2026-12-recruiting-agent-ecosystem.md`](docs/research/2026-12-recruiting-agent-ecosystem.md)。
- **真实试点前仍需补齐**：可信 `sent_at`、域名/PKI 身份与在线密钥目录、发现层协议与反垃圾、端到端加密与元数据保护；面试、评估与 Offer 承诺层继续后移。
- **后续研究议题**：面试/评估/Offer 承诺层、删除与撤回证明、多主体委托链、匹配公平性与元数据保护。

以下事项仍待项目所有者拍板：目标部署法域与合规基线、可信时间/中继/端到端加密方案、运行时首批 ATS/简历库与字段映射优先级。

## 什么时候不该用 A2H

| 场景 | 更合适的系统 | 原因 |
|---|---|---|
| 高度信任的双方（内部转岗、熟人合作） | 直接沟通 + 合同/邮件确认 | 协议结构化开销大于收益 |
| 低价值、大批量、海投式招聘 | 招聘平台 / ATS 筛选 | 双向协商与人工审批成本过高 |
| 双方都不愿向对方披露任何字段 | 可信中立撮合、隐私集合求交（PSI）/安全多方计算 | A2H 不提供零知识匹配 |
| 以监管审计、反歧视举证为核心 | 合规招聘系统 + 独立审计 | A2H 不验证公平性，不替代法律流程 |
| 仅需一次性收集表单 | 结构化申请表 | 不需要会话状态机与授权链 |

A2H 也不要求双方都有常驻在线 Agent：transcript 是可携带的 JSON Lines 文档，可以通过邮件、ATS 或人工上传交接，由任一方用 `a2h validate` 独立校验。详见 [`docs/architecture.md`](docs/architecture.md)。

## 许可

Copyright 2026 WangYuBo。本项目采用 [Apache License 2.0](LICENSE) 授权，详见 [NOTICE](NOTICE)。
