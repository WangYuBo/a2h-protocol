# 路线图与开放问题

**当前决定**　首先验证双方无需平台即可判断工作条件的能力。[M1](m1.md) 使用两套 TypeScript 端点和独立 Python 验证器。v0.2 以可验证授权与受控披露为核心，面试、评估和 Offer 后移。`a2h/0.2` 草案已完成签名 transcript、固定信任清单、可验证授权回执与离线验证（见 [`protocol-v0.2.md`](protocol-v0.2.md)）；下一阶段继续发展为可接入真实 ATS/简历库的运行时，传输绑定实现允许 Rust 或 TypeScript（首个参考绑定优先 TypeScript），暂不锁定任何单一 Agent 生态，调研见 [`research/2026-12-recruiting-agent-ecosystem.md`](research/2026-12-recruiting-agent-ecosystem.md)。

v0.1 已经固定会话语义与可执行校验器，并把自身限定为**承诺前（pre-commitment）协议**：止于相互介绍，不覆盖面试、评估、Offer 等承诺层动作。下面按“先让协议可用且可信”的顺序列出后续工作；优先级可以调整，但身份、可信时间与传输绑定应排在任何真实数据试点之前。用「元反空」重审的过程与已修问题见 [`meta-review.md`](meta-review.md)；Agent 协议选型调研（A2A/MCP/AP2/UCP 等）见 [`research/2026-12-agent-protocols.md`](research/2026-12-agent-protocols.md)。

## 1. 近期（v0.2 前应完成）

`a2h/0.2` 草案已完成其中与可验证授权/受控披露相关的核心工程：规范 JSON 签名行与 `prev` 哈希链、固定信任清单（`message`/`human`/`policy` 密钥分离）、可验证授权回执（绑定会话、动作、目的、字段、范围、主体哈希与时效，单 transcript 重放检测）、离线验证器与 `verify-v02`、签名示例。以下保留完整目标，并标出仍未完成的部分。

### 1.1 传输绑定与消息完整性
- 部分完成：v0.2 已定义消息签名与规范化序列化（`docs/protocol-v0.2.md`），但尚未定义生产级 HTTPS+JSON 绑定与投递确认/重试窗口。
- 仍需明确投递确认、重试窗口、因果顺序、时钟偏差与离线暂存。
- 仍需提供可信 `sent_at`（认证传输时间戳、可信时间或回执）——v0.2 的 `sent_at` 仍是发送方声明。
- 仍需决定中继模型：只转发密文，还是作为可信协调者；对应定义端到端加密载荷。

### 1.2 身份与授权回执
- 部分完成：v0.2 使用固定信任清单与 Ed25519 公钥按用途分离，支持密钥轮换/替换清单；但清单通过带外固定，尚无域名绑定、在线密钥目录与在线吊销。
- 仍需 Principal/企业身份证明（如何证明“这是某公司的招聘 Agent”）。
- 已完成核心：`authorization.ref` 升级为可验证回执（见 `docs/protocol-v0.2.md`），绑定会话、动作、目的、字段、范围、主体哈希、期限与密钥用途，区分 `policy`/`human` 的密码学证据。
- 部分完成：单 transcript 内检测回执与 nonce 重放；跨 transcript 的全局重放防护仍需部署方持久化。

### 1.3 发送前披露控制（Agent 实现侧）
- 已完成参考模块：`src/a2h/policy.py` 提供字段敏感级别、目的相关性、自动授权白名单、TTL 上限与宽通配符告警。
- 已完成参考流程文档：`docs/policy-and-approval.md` 给出“模型输出 → 策略检查 → 结构化消息”，证明对话模型不能直接生成 `human` 授权。

### 1.4 发现层最小约定
- Intent 的发布/下架/版本切换、过期清理与 PII 检查。
- 反垃圾的最小机制：速率限制、举报、区块/屏蔽、信誉来源（协议外）。
- 是否需要一个最小的公开 Intent 协议（或直接复用现有发现机制），暂不引入中心注册表。

### 1.5 便携/离线模式
- 部分完成：v0.2 把签名 transcript 作为一等交付物，提供规范 JSONL、`prev` 哈希链与离线 `a2h verify-v02`。
- 仍需定义文件合并与并发分叉处理（双方各自追加后如何合并、以哪条日志为准）。
- 已提供“无需常驻 Agent”的流程说明：邮件/ATS/人工上传交接 + 任一方的本地校验器。
- 仍需记录并测试并发合并、重复投递与版本分叉的边界。

## 2. 中期（真实试点需要）

### 2.1 承诺层（后续独立设计）
v0.1 止于相互介绍；以下动作进入高承诺区，需要独立设计、双方人工批准与可验证回执：
- `interview.propose/respond`：时间窗、时区、形式、参与人（仍不含联系方式）与双方人工批准。
- `assessment.request/respond`：何时允许发测试/作业、使用范围、期限与删除。
- `offer.propose/respond`：条款版本、有效期、撤回、授权链。
- 设计原则不变：对话不做承诺，所有高价值动作需要显式同意与审计；不要把招聘特有动作硬塞进核心四态状态机。

### 2.2 数据生命周期与删除证明
- 接收方如何记录对端数据的来源、目的、TTL 与撤销状态。
- 撤回/关闭后的删除回执（receipt）格式与可验证性；派生索引、摘要、缓存与模型记忆的处理边界。
- 保留期与法律留存义务冲突时的最小披露策略。

### 2.3 多主体与委托链
- 猎头/招聘外包/内推等中介同时代表多个 Principal 时的授权链。
- 一个 Agent 代表多个候选人/岗位时，授权作用域与数据隔离。
- 是否允许“再披露”以及如何建模单独同意。

### 2.4 匹配质量、解释与公平性
- `basis` 的最小解释规范与校准（`assessment` 的含义与置信度）。
- 本地匹配评测方法：召回、误配、跨群体差异、解释忠实度。
- 对受保护特征的处理：禁止作为输入、去偏评估、可解释拒绝理由。
- 候选人侧与招聘方侧排序分歧的解决机制（结构化反馈，不泄露隐私）。

### 2.5 元数据保护
- 评估 `agent_id`、消息时序、长度、频率与关闭原因编码的侧信道风险。
- 在传输绑定中探索批量投递、填充、盲路由与延迟转发；不改变核心 Schema。
- 为“沉默即拒绝”的本地过期视图提供统一语义（无需双方交换消息即可判断失效）。

## 3. 长期 / 研究议题

- 可验证资历（学历、雇主、证书、背调）的可选证明格式；是否支持零知识证明避免过度披露。
- 跨协议桥接：与现有 Agent 间协议、ATS/HRIS、招聘平台和 MCP 工具生态的关系与最小映射。
- 声誉与争议解决：误用授权、虚假证据、拒绝删除的申诉与可观察后果。
- 治理：协议版本提案、兼容性政策、参考实现与测试套件认证。
- 国际化合规：地区劳动法、数据保护、自动化决策告知与审计接口。

## 4. 本仓库工程任务（已完成）

以下工程任务已经完成：

- JSON Schema 测试向量（[`conformance/v01/vectors.json`](../conformance/v01/vectors.json)）与确定性模糊测试（[`tests/test_fuzz.py`](../tests/test_fuzz.py)），并修复模糊测试发现的时区换算溢出崩溃。
- 多会话 transcript、拒绝/撤回/过期完整示例文件（[`examples/`](../examples/README.md)；`minimal-path` 已覆盖最小路径）。
- 校验器稳定的机器可读错误对象（路径、错误码、关联消息 ID）；`a2h validate --json` 失败时输出稳定 JSON 错误对象。
- 传输绑定模拟器（内存/HTTP）：[`src/a2h/transport.py`](../src/a2h/transport.py)，说明见 [`docs/transport-simulator.md`](transport-simulator.md)。
- 审批回执与策略检查器参考模块：[`src/a2h/policy.py`](../src/a2h/policy.py)、[`src/a2h/approval.py`](../src/a2h/approval.py)，说明见 [`docs/policy-and-approval.md`](policy-and-approval.md)。
- 英文版规范：[`docs/protocol.en.md`](protocol.en.md)，方便外部评审。
- **v0.2 草案 (`a2h/0.2`)**：[`docs/protocol-v0.2.md`](protocol-v0.2.md)、[`schemas/v0.2/`](../schemas/v0.2/)、[`src/a2h/v02.py`](../src/a2h/v02.py)、[`examples/v02/`](../examples/v02/README.md)、[`tests/test_v02.py`](../tests/test_v02.py)；包含签名 transcript、信任清单、可验证授权回执与 `a2h verify-v02`。
- 工程护栏：7 条硬约束写入 [`CLAUDE.md`](../CLAUDE.md) / [`AGENTS.md`](../AGENTS.md)，架构边界、公共 API 快照、模块大小与 Schema 一致性测试见 [`tests/test_architecture.py`](../tests/test_architecture.py)，一键验收 `sh scripts/check`，完整说明见 [`docs/engineering-principles.md`](engineering-principles.md)。

## 5. 项目所有者决策与开放问题

### 已定

- **仓库与许可**：仓库名 `a2h-protocol` / A2H，已发布到 [GitHub 公开仓库](https://github.com/WangYuBo/a2h-protocol)，采用 [Apache-2.0](../LICENSE) 许可。
- **首个传输绑定与实现语言**：允许 **Rust 或 TypeScript**。首个参考绑定建议先做 **TypeScript**（Node.js 24 已用于 M1 端点，具备内置 Ed25519、JSON 与 HTTP/Web 标准能力，可复用现有测试链）；Rust 作为后续高性能/硬化实现候选。两种实现必须共享同一套测试向量与协议语义。
- **现有 Agent 协议/招聘平台生态对齐**：暂不锁定任何单一生态。调研见 [`research/2026-12-recruiting-agent-ecosystem.md`](research/2026-12-recruiting-agent-ecosystem.md)：没有占主导地位的招聘专用 Agent 协议；最接近的是 A2A 草案扩展 **Kitso Handshake** 与基于 MCP 的 **OJCP**；ATS 侧以厂商 MCP/API 为主（Greenhouse、Workday、Workable、Ashby 等）。策略：A2H 核心保持独立，通过适配层对接 A2A/MCP/OJCP 与 HR Open Standards，不把核心状态机改成其他协议状态机。
- **参考实现发展方向**：继续发展为**可接入真实 ATS/简历库的运行时**，不再停留在“规范 + 校验器 + 模拟器”。核心协议与校验器保持版本独立；运行时通过本地 MCP/适配器桥接简历库、岗位库、ATS 与审批箱，复用现有策略检查器与审批回执模块。

### 仍待拍板

1. 目标部署法域与合规基线（影响保留期、审计字段与自动化决策要求）。
2. 传输绑定中可信 `sent_at`、中继模型与端到端加密的具体方案（认证时间戳/投递回执/TSA 选择）。
3. 运行时首批接入的 ATS/简历库供应商与字段映射优先级（是否以 HR Open Standards JSON 作为内部规范模型）。
4. 是否/何时发布 A2A 独立扩展或 OJCP 适配器，以及是否与 Kitso Handshake 等外部草案做兼容性对照。

## 6. 运行时接入阶段（方向已定）

目标：让 A2H Agent 通过本地运行时接入真实 ATS/简历库，同时保持核心协议版本独立与“数据不出域”边界。

1. **传输绑定参考实现**：TypeScript（Rust 可选）实现 HTTPS+JSON 绑定，复用 v0.2 签名行、信任清单与授权回执；先完成 loopback/离线交接与可信时间扩展点，再补投递确认、重试与时钟偏差处理。
2. **本地数据与审批桥**：MCP 优先（stdio 本地同信任域，远程用 OAuth）；接入简历库、岗位知识库、审批箱与 ATS。ATS 优先使用厂商原生 MCP/OAuth（如 Greenhouse、Workday、Workable、Ashby），缺少原生支持时使用 API 适配器。
3. **策略与审批运行时**：把 `policy.py` 策略检查、`approval.py` 审批回执、`v02.py` 签名/验证与审计日志串成发送前流程；模型输出不能直接生成 `human` 授权；写操作（移动阶段、发消息、提交申请）必须经过明确人工确认。
4. **发现与互操作适配器（可选）**：A2H Intent → OJCP 岗位上下文/岗位 feed；A2A 独立扩展（自有域名、默认关闭、显式启用）；HR Open Standards JSON 字段映射。
5. **试点验收**：使用 ATS 沙盒/测试租户做端到端试点；指标至少包括越权披露拦截率、信息泄漏率、人工回执可验证率与审计完整性。具体供应商、法域与合规基线待拍板。
