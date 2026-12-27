# Agent 间协议调研与 A2H 选型建议

- **调研快照日期**：2026-12-26
- **服务对象**：`32-a2h-protocol`（A2H v0.1，承诺前招聘协调协议）
- **方法**：Deep Research 工作流（5 个检索角度 → 28 个来源 → 140 条主张 → 25 条进入 3 票对抗核验，22 条确认、3 条否决），随后补充核查 A2A、MCP、AP2、UCP、AG-UI、ANP、ACP、Zed ACP、LangChain Agent Protocol、AGNTCY 的一手官方页面。
- **原始产物**：
  - `docs/research/raw/2026-12-agent-protocols.workflow-output.json`（工作流最终结果与日志）
  - `docs/research/raw/2026-12-agent-protocols.workflow-journal.jsonl`（各子 Agent 的返回结果）
- **可信度说明**：官方规范、仓库与治理公告视为强证据；行业博客与学术预印本仅作辅助，预印本结论均标明局限。未归档原始网页快照，链接可能变化。

## 0. 结论先行

1. **协议生态已经分层。** A2A 承担 Agent↔Agent 任务互操作，MCP 承担 Host↔工具/上下文，AG-UI 承担 Agent↔用户界面，AP2/UCP 承担商务与支付授权，ACP（Zed）承担编辑器↔编码 Agent；ANP 与 AGNTCY/SLIM 提供去中心化/传输/目录的替代或补充路线。
2. **没有协议可以直接拿来充当 A2H。** 通用协议只提供任务、消息、工具或支付原语；A2H 的差异点是**招聘场景下逐字段、按目的、带期限、可撤回的披露授权，以及“对话不等于同意”的会话语义**。据两篇 2026 年预印本（未评审、单评分者），现有协议普遍缺少可被下游独立验证的委托授权链、字段级同意与情境完整性原语。
3. **A2H 应保留核心语义，复用四类外部构件**：
   - **A2A**：Agent Card 的 `.well-known` 载体、JWS+JCS 签名方式、扩展治理与任务/异步模型；
   - **MCP**：本地数据库/知识库/审批系统的工具桥（尤其 stdio 本地模式）；
   - **AP2**：open/closed mandate、Trusted Surface、SD-JWT、哈希绑定与回执——用于把 `authorization.ref` 升级为可验证人工授权回执；
   - **UCP / AG-UI**：profile 发现与能力协商、RFC 9421 签名身份绑定，以及人工审批台的 interrupt/resume 交互模式。
4. **不建议采用**：已并入 A2A 并停更的 IBM/BeeAI ACP；把 MCP 当对等通信/授权底座；把 A2A 当完整同意与授权引擎；把 AP2/UCP 当招聘协议；依赖 ANP 草案核心；把 AGNTCY/SLIM 或 LangChain Agent Protocol 作为近期核心依赖。

## 1. 协议地图

### 1.1 严格意义的 Agent↔Agent 协议

| 协议 | 解决的问题 | 关键现状（截至 2026-12） | 对 A2H |
|---|---|---|---|
| **A2A（Agent2Agent）** | 跨框架、跨厂商的 Agent 发现、任务委派、同步/流式/异步协作 | Google 2025-04 发布，2025-06 入 Linux Foundation；2026-03 发布 v1.0；2026-08-17 加入 AAIF（Linux Foundation 下）；Apache-2.0；规范页当前发布版本 1.0.0 | **复用构件与生态通道**，不做授权底座 |
| **ANP（Agent Network Protocol）** | 基于 DID 的去中心化 Agent 描述、发现、通信与支付元协议 | 最新规范集 1.2，1.0/1.1 已归档；`ANP-06` 元协议与 `ANP-10` 支付为 Draft，群组 E2EE P6 为 Candidate | **观察**，不作 v0.1/v0.2 依赖 |
| **AGNTCY / SLIM** | Agent 目录（OASF）、可验证身份、SLIM 安全消息层、可观测性 | 2025-07-29 加入 Linux Foundation；与 A2A/MCP 互操作；目录/消息有 IETF 草案，部署面小于 A2A/MCP | **长期参考**：未来 E2EE 中继/目录；MVP 不依赖 |
| **ACP（IBM/BeeAI Agent Communication Protocol）** | REST 风格的 Agent 间消息与任务协议 | 2025-08-29 宣布并入 A2A；团队停止独立开发、仓库归档；与 Zed ACP 重名 | **不适合新项目采用** |

### 1.2 相邻层协议

| 协议 | 层级 | 关键现状（截至 2026-12） | 对 A2H |
|---|---|---|---|
| **MCP（Model Context Protocol）** | Host–Client–Server 的工具/上下文协议 | Anthropic 发起，AAIF 创始项目；当前规范 2026-07-28：无状态、每请求携带协议版本与能力、`server/discover` 为 MUST；任务移入扩展；新规范/代码贡献 Apache-2.0（旧 MIT 贡献保留），文档 CC-BY-4.0 | **直接用于本地数据/工具桥**；不做对等传输/授权层 |
| **AP2（Agent Payments Protocol）** | Agent 支付授权与可验证凭证 | v0.2；标准化移交 FIDO Alliance 的 Agentic Authentication / Payments 工作组；Checkout/Payment Mandate、open/closed、SD-JWT、非 Agent 的 Trusted Surface；A2A/UCP 扩展 | **不直接采用**；mandate 设计是最值得借鉴的部分 |
| **UCP（Universal Commerce Protocol）** | Agent 商务/结账协议 | 规范页版本标识 2026-08-25；`/.well-known/ucp` profile、能力交集协商、mTLS / RFC 9421 HTTP 消息签名、`UCP-Agent` profile 身份绑定；集成 AP2、A2A、MCP | **不适用招聘**；借 discovery/profile/能力协商 |
| **AG-UI** | Agent↔用户界面的事件协议 | 稳定 1.0、1.1 草案；一次 `RunAgentInput` + 有序事件流；HTTP+SSE / HTTP+Protobuf；interrupt/resume；要求副作用工具调用前用户同意 | **不作线协议**；可选人工审批 UI |
| **LangChain Agent Protocol** | 单个 Agent 服务的 HTTP API | MIT；OpenAPI；Runs / Threads / Store；LangGraph Platform 为其商业超集；不是跨组织互操作标准 | **不适用于跨 Agent 协作**；仅内部服务 API 参考 |
| **ACP（Zed / Agent Client Protocol）** | 编辑器 ↔ 编码 Agent | v1 稳定；v2 于 2026-11-20 进入 Preview，尚未冻结；Apache-2.0；与 IBM/BeeAI ACP 无关 | **不适用** |

## 2. 关键协议事实档案

### 2.1 A2A

- **治理与版本**：2025-04 由 Google 发布，2025-06 捐赠给 Linux Foundation，2026-08-17 加入 AAIF。v1.0 是首个稳定规范，约 2026-03 发布；规范页当前列出 1.0.0（历史 0.3.0 / 0.2.6 / 0.1.0）。Apache-2.0。
- **技术结构**：规范分为 Canonical Data Model（Protocol Buffers）、Abstract Operations、Protocol Bindings 三层；绑定覆盖 JSON-RPC 2.0、gRPC、HTTP+JSON/REST 及自定义绑定。核心操作围绕任务：发送消息、流式发送、查询/列出/取消/订阅任务、推送通知。Agent 被视为不透明应用，内部状态、记忆和工具实现不暴露。
- **Agent Card 与签名**：
  - Agent Card 是 `.well-known` 风格的 JSON 元数据，可声明 `securitySchemes` / `security`。
  - `signatures` 可选；Agent Card **MAY** 用 JWS（RFC 7515）签名，签名前必须用 JCS（RFC 8785）规范化（规范化对象不含 `signatures` 字段）。
  - `AgentCardSignature` 的 protected header 必须含 `alg`、`kid`；支持多签名以支持密钥轮换；过期/撤销密钥不得用于验证。
  - 签名证明的是**真实性、完整性与来源**，**不证明**卡片中声明的能力；能力只是 Agent 自己声明的字段。
- **授权与同意**：
  - A2A 依赖成熟 Web 安全模式：每次入站请求必须认证（API key、HTTP auth、OAuth 2.0、OpenID Connect、mTLS 等），再按本地策略授权。
  - `TASK_STATE_AUTH_REQUIRED` 仅表示继续任务需要额外授权；规范明确**不定义**该授权决定/凭证的范围、表示、有效期或撤销语义，且状态转换本身不构成授权。
  - A2A 不提供字段级披露同意、目的限制、人工回执验证或 A2H 式会话状态机。
- **扩展治理**：`a2aproject` 组织外任何人可独立发布扩展；组织内只有 Official / Experimental 两级。Official 需 Apache-2.0、生产级参考实现、文档、采用证据、维护承诺与 TSC 投票；SDK 一旦实现扩展/自定义绑定，必须默认禁用、显式启用。
- **对 A2H**：
  - 直接复用：Agent Card 风格的公开 Intent 卡；JWS+JCS 签信封、Intent、审批回执；多签名/密钥轮换思路；以自有域名的独立扩展接入 A2A 生态。
  - 借鉴：任务/流式/异步推送用于 v0.2 承诺层；`auth-required` 与“状态转换不是授权”的边界表述。
  - 不采用：A2A 任务状态机作为 A2H 核心；A2A 作为同意/授权账本。

### 2.2 MCP

- **治理与许可**：Anthropic 于 2024 年底推出；AAIF 创始项目。2026-08-04 官方 issue 确认许可调整：新代码与规范贡献 Apache-2.0，文档 CC-BY 4.0，原有 MIT 贡献保留原许可。
- **2026-07-28 规范变化**：
  - 移除协议级会话、`Mcp-Session-Id` 与 `initialize`/`notifications/initialized` 握手；每个请求通过 `_meta` 携带 `protocolVersion`、`clientCapabilities`，实现无状态、自包含请求。
  - 新增 `server/discover`（MUST 实现），用于声明支持的版本、能力与身份。
  - 引入 Multi Round-Trip Requests（MRTR）替代服务端主动请求；Tasks 移出核心成为官方扩展；SSE 断线不再恢复/重投。
- **架构与安全**：
  - Host 负责创建 Client、控制权限、执行安全策略与用户同意；每个 Client 只连接一个 Server；Server 不应读取完整对话，也不应看到其他 Server 的内容。
  - 规范把“用户同意与控制、数据隐私、工具安全”列为原则，但明确 **MCP 本身无法在协议层强制执行**，实现者需自行建设同意与授权流程。
  - 本地 stdio 与父进程处于同一信任域；HTTP 场景由授权层（OAuth 2.1 等）与 Host 负责访问控制。
- **对 A2H**：
  - 直接使用：为简历库、岗位知识库、ATS、审批箱实现 MCP Server，由 A2H Agent 作为 Host 调用的本地工具桥；优先 stdio，本地不把数据发到公网。
  - 不采用：把 MCP 当 Agent↔Agent 传输、长会话账本或授权/同意协议；MCP 的无状态请求模型与 A2H 会话回放模型正交。

### 2.3 ACP（IBM/BeeAI）与 ACP（Zed）

- **IBM/BeeAI ACP**：2025-03 推出并随 BeeAI 捐赠给 Linux Foundation；2025-08-29 官方宣布与 A2A 合并，ACP 停止主动开发，相关技术与经验贡献给 A2A，BeeAI 通过 `A2AServer`/`A2AAgent` 适配 A2A。**新项目不要采用**；历史资料容易与 Zed ACP 混淆。
- **Zed Agent Client Protocol**：连接编辑器与编码 Agent（Client↔Agent），v1 稳定，v2 于 2026-11-20 进入 Preview（未冻结）；Apache-2.0。**与招聘双边协商无关**。

### 2.4 ANP

- 规范页显示最新规范集为 1.2；1.1/1.0 已归档。各文档独立维护成熟度：
  - `ANP-06 Agent Communication Meta-Protocol`：Draft
  - `ANP-10 Agent Payment Protocol`：Draft
  - Messaging `P6` 群组端到端加密：Candidate
  - 其余描述/发现、DID:WBA、直接 E2EE 等文档未标 Draft，但页面也没有“Standard”标签。
- 路线包括 DID:WBA 身份、Agent 发现、直接/群组 E2EE、支付。**近期不适合作为依赖**；可关注其 DID/身份与 E2EE 设计。

### 2.5 AGNTCY / SLIM

- 2025-07-29 加入 Linux Foundation。四大组件：Directory / OASF（发现与能力描述）、Identity、SLIM（安全低延迟消息层）、Observability。
- 官方定位与 A2A、MCP 互操作：A2A Agent 与 MCP Server 可通过目录被发现，并借助 SLIM 跨平台协作。
- 对 A2H：**长期可选的 E2EE 中继、目录与身份层参考**；当前成熟度和部署面不足，不建议 MVP 引入多层依赖。

### 2.6 AP2

- **治理**：v0.2 文档与 GitHub 仓库（Apache-2.0）；标准化工作移交 FIDO Alliance 的 Agentic Authentication 与 Payments 技术工作组。
- **角色**：Shopping Agent、Merchant、Credential Provider、Merchant Payment Processor、Trusted Surface（必须是非 Agent 界面）；另涉及 Network / Issuer。
- **Mandates**：
  - **Checkout Mandate**：向商家证明 Shopping Agent 获准购买其组装的 Checkout；**Payment Mandate**：向凭证提供方、网络、支付处理方证明获准为特定 Checkout 付款。
  - 每类都有 **open**（购物车/金额定稿前的目标与约束）与 **closed**（对已定稿 Checkout 或具体金额的授权）。
  - 使用 **SD-JWT** 承载可验证数字凭证，支持选择性披露；用哈希将 closed mandate 绑定到已定稿 Checkout 及其条款。
  - Human Present 场景用户签 closed mandate；Human Not Present 场景用户签 open mandate，并把 Agent 公钥写入 `cnf`，由 Agent 再签 closed mandate；验证方始终收到 closed mandate。
  - 约束示例：允许商家、商品行项目、金额范围、允许收款方、支付工具、预算、执行日期等；接受/拒绝后返回 Checkout Receipt 或 Payment Receipt。
  - 作为 A2A、UCP（并提及 MCP）的扩展运行，是商务协议中的安全特性。
- **对 A2H**：不采用支付语义，但**强烈建议借其结构**：把 `authorization.ref` 升级为“open 委托 → closed 回执”的可验证链条，由独立于对话模型的 Trusted Surface 签署，哈希绑定到具体字段/purpose/expiry/session/nonce，并用 SD-JWT/JWS 选择性披露。

### 2.7 UCP

- 规范页版本标识 2026-08-25；开放商务互操作标准，涉及平台、商家、支付服务商、凭证提供方。Apache-2.0。
- **发现与协商**：商家在 `/.well-known/ucp` 发布 profile；平台在每个请求中携带自己的 profile URI（HTTP 用 `UCP-Agent: profile="..."` 头，MCP 用参数 meta）；版本选择与能力协商分离，能力取交集、扩展按父能力剪枝、schema 校验后组合。
- **身份与签名**：支持 API Key、OAuth 2.0、mTLS、RFC 9421 HTTP Message Signatures；`UCP-Agent` profile 不仅是路由，还用于默认密钥解析与身份绑定；多签名逐个验证，至少一个成功；密钥轮换/撤销通过更新 profile 的 `keys[]`。
- **与其他协议**：MCP 作为服务传输绑定（`tools/call`）；A2A 作为可选传输绑定；AP2 作为支付扩展 `dev.ucp.common.payment.ap2_mandate`。
- **对 A2H**：不采用商务语义；可借鉴 `.well-known` 发现、profile 版本化、能力交集与“请求者 profile URI + 签名”绑定身份的模式。

### 2.8 AG-UI

- 定位是 **Agent↔用户界面**协议，不是 Agent↔Agent 协议；规范 1.0 稳定、1.1 草案；结构以 JSON Schema 为权威、行为以规范文本为权威。
- 模型：一次请求输入（threadId、runId、messages、tools、state、context 等），返回一条有序类型化事件流，覆盖文本、工具调用、推理、共享状态、进度等；传输包括 HTTP+SSE、HTTP+Protobuf 及自定义绑定契约。
- 关键模式：流式事件、快照-增量、**interrupt/resume**；安全要求包括副作用工具调用前取得用户同意且不得伪称已批准、模型输出视为不可信、状态/消息中不放密钥、不将流式内容作为可执行标记渲染。
- **对 A2H**：可用作**人工审批台/前端**的交互协议（把授权请求推送给 Principal，并收集 approve/deny），不进入 A2H 线协议。

### 2.9 LangChain Agent Protocol

- MIT；框架无关的 OpenAPI，用于在生产环境服务 LLM Agent：Runs（同步/流式/后台执行）、Threads（多轮状态与历史、并发控制）、Store（长期记忆命名空间）；LangGraph Platform 提供商业超集实现。
- 面向单个 Agent 服务的 HTTP API，不是跨组织联邦/互操作标准；旧 streaming 子协议已弃用。
- **对 A2H**：不采用；仅在内部 Agent 服务接口层面参考 Runs/Threads/Store 划分。

### 2.10 学术研究给出的定位证据

- HAL 预印本（单评分者，截止 2026-Q1）：对 8 个协议的授权轴评估中，没有一个达到最高级 3；ACP=0，A2A/MCP/AGNTCY=1，ANP/Coral/LOKA/ACNBP=2；AP2 的 mandate 结构达到 3 级但属未评分的商务层。
- arXiv:2606.19135（2025-07 快照，非实测）：评估 9 个协议，指出普遍缺少隐私/合规/策略原语，发现机制以集中/静态为主；提出候选分层：身份/传输 → 发现 → MCP → 任务 → 协商。
- 这些结论支持 A2H 的差异化假设，但属于未评审预印本，不能当作“法律级”事实；引用时需保留局限说明。

## 3. 选型矩阵

### 3.1 值得直接使用/复用

| 构件 | 用法 | 注意 |
|---|---|---|
| A2A Agent Card 模式 | 把 A2H Intent/能力发布为 `.well-known` JSON 文档；版本化、可过期、签名 | Intent 只放粗粒度公开信息，禁止 PII |
| JWS（RFC 7515）+ JCS（RFC 8785） | 签消息信封、Intent、授权回执；多签名支持密钥轮换 | 签名只证完整性与来源，不证能力/事实 |
| A2A 扩展通道与治理 | 以自有域名命名空间发布 A2H 扩展；如需 Official 路径需 Apache-2.0 + TSC | SDK 已实现扩展默认禁用、显式启用 |
| MCP（stdio / HTTP） | 本地简历库、岗位知识库、ATS、审批箱的工具桥；stdio 本地同信任域；HTTP 用 OAuth 2.1 | 不承载 A2H 会话与同意；由 Agent 做策略 |
| JWS/JCS/SD-JWT/OAuth 2.1/mTLS | 标准化的签名、选择性披露、传输认证构件 | 不重复造密码学格式 |
| AG-UI（可选） | 人工审批 UI 的事件流、interrupt/resume | 只是 UI 层，不改变 A2H 状态机 |

### 3.2 值得借鉴

| 来源 | 借鉴点 | 对 A2H 的落点 |
|---|---|---|
| **AP2** | open/closed mandate、非 Agent Trusted Surface、SD-JWT 选择性披露、哈希绑定到最终条款、receipt | v0.2 把 `authorization.ref` 升级为封闭 Schema 的可验证回执（签发人、主体、session、字段、purpose、expiry、nonce、签名） |
| **A2A** | 任务/流式/异步/推送模型；`auth-required` 仅表示需要授权，不定义授权语义 | v0.2 承诺层（面试/评估/Offer）对接；保持“状态转换≠授权” |
| **UCP** | `.well-known` profile、版本/能力交集协商、profile URI 参与签名身份绑定、RFC 9421 | 将来的发现层与签名绑定设计 |
| **AG-UI** | interrupt/resume、副作用前明确同意、不可信模型输出、渲染隔离 | 人工审批台/同意确认 UX |
| **AGNTCY / SLIM** | 目录 + 身份 + E2EE 消息叠加在 A2A/MCP 之上；中继不读明文 | 长期中继/盲路由选项，MVP 不引入 |
| **ANP** | DID:WBA 身份、端到端加密、协议元层 | 长期去中心化身份参考 |
| **学术评测** | 把“越权拦截、信息泄漏、仅输出审计遗漏、回执可验证率”作为指标 | 试点验收指标参考；引用预印本时要标明局限 |

### 3.3 不适合

| 协议/做法 | 不适合的原因 | 例外 |
|---|---|---|
| IBM/BeeAI ACP | 已并入 A2A，停止独立开发并归档 | 仅历史参考 |
| Zed ACP | 编辑器↔编码 Agent，不是跨组织双边协商 | 内部编码 Agent 工具链 |
| MCP 作为对等消息/授权层 | Host–Client–Server；无状态；协议层无法强制同意；身份自报限制 | 只做本地工具/数据桥 |
| A2A 作为完整同意/授权引擎 | 无字段级同意、目的限制、撤回、人工回执验证；`auth-required` 不定义凭证语义 | 做任务互操作与扩展承载 |
| AP2 / UCP 作为招聘协议 | 支付/结账语义强耦合，角色与条款面向商务 | 借 mandate、profile、签名模式 |
| ANP 作为近期依赖 | 核心 ANP-06/10 仍 Draft，群组 E2EE Candidate | 长期观察 |
| AGNTCY/SLIM 作为 MVP 依赖 | 组件多、采用面较小、需要目录+身份+消息一起引入 | 未来 E2EE 中继评估 |
| LangChain Agent Protocol 作为跨组织协议 | 单 Agent 服务 API，不是联邦标准 | 内部 Agent 服务接口 |
| AG-UI 作为 A2H 线协议 | 面向用户界面，不是 Agent 间协商 | 人工审批台 |
| 中心化注册/撮合 | 与“数据不出域”冲突；发现层集中化风险 | 最小公开 Intent 检索 |

## 4. 对 A2H 的落地建议

### 4.1 分层架构

```text
发现/跨生态：.well-known Intent 卡（Agent Card 风格；JWS+JCS 签名）
                    │
A2H 核心（自研）：Intent → Match → Disclosure Grant → Evidence → Introduce → Close
                    │                         │
本地数据桥：MCP（stdio 本地，HTTP+OAuth 2.1 远程）   可验证回执：AP2 风格 open/closed + JWS/JCS/SD-JWT
                    │
传输：Portable JSONL → HTTPS+JSON（OAuth 2.1/mTLS、可信时间戳）→ 可选 SLIM 中继
```

### 4.2 优先级

1. **先定许可证。** 若计划走 A2A 生态扩展甚至 Official 路径，Apache-2.0 是务实选择（Official 扩展要求 Apache-2.0）；若不接入则独立决定。本仓库已于 2026-12 采用 Apache-2.0。
2. **v0.2 核心：把 `authorization.ref` 变成可验证回执。** 采用 AP2 式 open/closed mandate 与 Trusted Surface 思路：封闭 Schema 定义签发方、Principal、Agent、`session_id`、字段集合、`purpose`、`expires_at`、`nonce`、内容哈希与签名；支持 selective disclosure（SD-JWT）与哈希绑定；审批生成路径必须独立于对话模型。
3. **传输绑定：HTTPS+JSON。** JWS+JCS 签 `from`、`sent_at`、`payload`；OAuth 2.1/mTLS + 域名/JWKS 绑定 `agent_id`；加可信时间戳/回执解决 `sent_at` 自证问题；保持与 Portable JSONL 语义等价。
4. **MCP 本地桥。** 为简历库、岗位知识库、审批箱写最小 MCP Server，优先 stdio；A2H Agent 做策略、授权与日志，MCP 只暴露受控查询与动作，不把原始数据库交给模型。
5. **A2A 互操作层。** 用 `.well-known` Intent 卡发布公开信息；以自有域名独立扩展接入 A2A（默认关闭、显式启用）；v0.2 承诺层若用 A2A 任务/流式模型，再评估 A2A 扩展。**不要把 A2H 的四态状态机改写成 A2A 任务状态机。**
6. **可选增强**：AG-UI 做人工审批台；未来需要 E2EE 中继时再评估 AGNTCY/SLIM；ANP/DID 持续观察。
7. **最小试点路线**：Portable JSONL → 两个本地 MCP Server + 模拟审批台 → HTTPS+JWS 绑定 → A2A 独立扩展样例。验收指标：越权披露拦截率、跨 Agent 信息泄漏率、仅输出审计遗漏率、人工回执可验证率。

## 5. 证据强度、校正与未核验事项

### 5.1 已核实的关键事实

- A2A 1.0.0 为当前发布规范（历史 0.3.0/0.2.6/0.1.0）；Agent Card 签名可选，采用 JWS（RFC 7515）+ JCS（RFC 8785），多签名用于密钥轮换，签名只证真实性与完整性，不证能力；`TASK_STATE_AUTH_REQUIRED` 不定义授权凭证语义。
- A2A 加入 AAIF（2026-08-17），由 Linux Foundation 托管；v1.0 约 2026-03 发布；Apache-2.0。
- IBM/BeeAI ACP 于 2025-08-29 宣布并入 A2A、停止独立开发。
- MCP 当前规范为 2026-07-28，无状态化；MCP 协议层不能强制同意；许可调整为 Apache-2.0（新贡献）+ MIT（旧贡献）+ CC-BY 4.0（文档）。
- AP2 v0.2、FIDO Alliance 移交、open/closed mandates、SD-JWT、Trusted Surface、哈希绑定与 receipt。
- UCP 规范页版本 2026-08-25、`.well-known/ucp`、能力交集、`UCP-Agent` 身份绑定、RFC 9421。
- AG-UI 1.0 的 Agent↔UI 定位、interrupt/resume 与安全要求。
- ANP 1.2 的 Draft/Candidate 状态；Zed ACP v2 为 Preview；LangChain Agent Protocol MIT 与 Runs/Threads/Store；AGNTCY 2025-07-29 入 Linux Foundation。

### 5.2 工作流否决（应避免的错误说法）

- ❌ “A2A 签名 Agent Card 可验证 Agent 声明的能力”——签名只覆盖卡片完整性与来源，不验证能力。
- ❌ 把学术论文的协议治理归属直接当作现状（例如称 A2A 与 agntcy 自称 MCP 扩展且 Anthropic 未背书）——论文表述存在时序/口径问题，应回到官方规范。
- ❌ 把“某来源称 A2A v1.0 新增签名 Agent Card”当作能力证明；签名机制在 0.3 已出现，v1.0 明确 JWS+JCS。

### 5.3 仍未核验/需后续跟进

- Visa TAP、Mastercard Agent Pay、ERC-8004、Coral / LOKA / ACNBP / AGRP / ACSP 等支付或学术协议；
- A2A 各部署环境的生产采用率、扩展实际发布状态；
- AGNTCY/SLIM 的生产部署与身份绑定默认策略；
- MCP 身份/委托相关工作（如 DPoP、ID-JAG、RFC 8693 等）与 A2H 回执的互通；
- 招聘场景的字段级披露/目的限制/删除证明能否形成行业 profile；
- 中国/欧盟等法域下 GDPR、EU AI Act、劳动与反歧视法规对保留期、自动化决策告知与删除证明的具体映射。

### 5.4 预印本局限

- HAL 预印本为单评分者、无 inter-rater，截止 2026-Q1；ACP/AGNTCY 在 2026-Q3 有状态变化。
- arXiv:2606.19135 为 2025-07 数据快照，非实测；其中引用的 AgentLeak 68.8% 为 OR 聚合泄漏率，仅输出审计遗漏 41.7%，样本与口径需回原文核对。
- 两篇论文的“没有协议达 3 级”“缺少字段级同意”等结论应作为研究假设，而非标准事实。

## 6. 全部来源（工作流 28 个）

1. https://github.com/agenticalliance/agenticalliance.com/wiki/Protocols — secondary / 生态全景
2. https://aiagentinterviews.com/blog/agent-protocol-stack-late-2026-mcp-a2a-acp-ag-ui — blog / 生态全景
3. https://hal.science/hal-05751265 — primary / 学术
4. https://arxiv.org/html/2606.19135v1 — primary / 学术
5. https://labs.cloudsecurityalliance.org/research/csa-research-note-aaif-agent-stack-standards-governance-2026/ — primary / 治理
6. https://www.mdpi.com/1999-5903/18/3/171 — secondary / 学术
7. https://a2a-protocol.org/latest/specification/ — primary / 官方规范
8. https://a2a-protocol.org/latest/topics/extension-and-binding-governance/ — primary / 扩展治理
9. https://modelcontextprotocol.io/specification/2026-07-28 — primary / 官方规范
10. https://lfaidata.foundation/communityblog/2025/08/29/acp-joins-forces-with-a2a-under-the-linux-foundations-lf-ai-data/ — primary / 治理
11. https://agent-network-protocol.com/specs/ — primary / 官方规范
12. https://arxiv.org/abs/2606.31498 — primary / 学术
13. https://arxiv.org/abs/2506.19676 — primary / 学术
14. https://arxiv.org/abs/2605.11487 — primary / 学术
15. https://arxiv.org/abs/2610.23078 — primary / 学术
16. https://doi.org/10.1038/s44387-026-00128-9 — primary / 学术
17. https://arxiv.org/abs/2511.03434 — primary / 学术
18. https://doi.org/10.1109/MS.2026.3662061 — primary / 学术
19. https://datatracker.ietf.org/doc/html/draft-yao-catalist-problem-space-analysis-01 — primary / IETF
20. https://arxiv.org/abs/2609.10871 — primary / 学术
21. https://arxiv.org/abs/2507.10644v4 — primary / 学术
22. https://www.alibabacloud.com/blog/603830 — blog / 采用现实
23. https://a2a-protocol.org/v1.0.0/specification/ — primary / 官方规范
24. https://modelcontextprotocol.io/specification/2026-07-28/basic/authorization — primary / 官方规范
25. https://aaif.io/blog/a2a-v1-0-a-builder-s-guide-part-2-migration-security-and-production — blog / 官方项目博客
26. https://github.com/a2aproject/a2a-python/tree/main/samples — primary / 官方样例
27. https://github.com/a2aproject/a2a-samples/tree/main/samples/python/agents/a2a_mcp — primary / 官方样例
28. https://datatracker.ietf.org/doc/draft-nandakumar-agent-sd-card/00/ — primary / IETF

### 补充核查的一手来源

- [A2A joins the Agentic AI Foundation（AAIF, 2026-08-17）](https://aaif.io/blog/a2a-joins-aaif)
- [A2A GitHub（Apache-2.0）](https://github.com/a2aproject/A2A)
- [MCP 2026-07-28 Changelog](https://modelcontextprotocol.io/specification/2026-07-28/changelog)
- [MCP Architecture](https://modelcontextprotocol.io/specification/2026-07-28/architecture)
- [MCP 许可证调整 issue #3197](https://github.com/modelcontextprotocol/modelcontextprotocol/issues/3197)
- [AP2 官方文档（v0.2 / FIDO Alliance）](https://ap2-protocol.org/llms-full.txt)
- [UCP 规范概览（2026-08-25）](https://ucp.dev/latest/specification/overview/index.md)
- [AG-UI 1.0 规范](https://docs.ag-ui.com/spec/1.0)
- [LangChain Agent Protocol](https://github.com/langchain-ai/agent-protocol)
- [ACP v2 Preview（Zed Agent Client Protocol）](https://agentclientprotocol.com/announcements/acp-v2-preview.md)
- [Linux Foundation 欢迎 AGNTCY](https://www.linuxfoundation.org/press/linux-foundation-welcomes-the-agntcy-project-to-standardize-open-multi-agent-system-infrastructure-and-break-down-ai-agent-silos)
- [FIDO Alliance 与 AP2 标准化](https://ap2-protocol.org/llms-full.txt)

## 7. 下一步决策清单

- [x] 选择许可证：采用 Apache-2.0（2026-12，见 [LICENSE](../../LICENSE)）。
- [ ] v0.2 是否将 `authorization.ref` 升级为可验证回执（AP2 风格）？
- [ ] 发现层采用 `.well-known` Agent Card/Intent 卡，还是先只保留 Portable JSONL？
- [ ] 是否将 A2H 发布为 A2A 独立扩展（自有域名 URI），以及何时做？
- [ ] MCP 本地桥先接哪些数据源（简历库 / 岗位知识库 / 审批箱）？
- [ ] 试点验收指标与阈值（泄漏率、拦截率、回执验证率）。
