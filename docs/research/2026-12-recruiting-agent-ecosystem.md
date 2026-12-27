# 2026-12 招聘 Agent 生态调研：现有协议与 ATS 接入

调研日期：2026-12-27。目的：回答“是否存在值得 A2H 优先对齐的现有 Agent 协议或招聘平台生态”，并为“接入真实 ATS/简历库的运行时”确定适配方向。

**结论先行**：目前没有一个占据主导地位的招聘专用 Agent 协议。最接近 A2H 的是 **Kitso Handshake**（A2A 草案扩展）；发现/投递侧有 **OJCP**（基于 MCP 的开放岗位上下文草案）；ATS 侧主要是各厂商自己的 MCP/API（Greenhouse、Workday、Workable、Ashby 等）。**建议不锁定单一生态，保持 A2H 核心独立，通过适配层对接 A2A/MCP/OJCP 与 ATS。**

## 1. 协议与生态对比

| 方案 | 类型/状态 | 与 A2H 的关系 | 建议 |
|---|---|---|---|
| **Kitso Handshake** | A2A 扩展；草案 v0.4.4（2026-06-02），wire 版本 v0.2；Apache-2.0 | 最接近的招聘领域邻居：consent-first hiring、L1/L2/L3 三档披露、确定性状态机、HMAC 签名事件、`/.well-known/handshake-v0.2.json` 发现；基于 A2A v1.0 | 保持观察；可作为 A2A 适配/兼容性对照；不直接采用 HMAC 事件替代 A2H 的 Ed25519 消息签名与可验证授权回执 |
| **OJCP（Open Job Context Protocol）** | 基于 MCP 的开放岗位上下文协议；README 标注 current release 0.3（2026-10-08），schema 命名空间仍为 `/v0.1/`；仍属早期提案/活跃开发；文档 CC-BY-4.0、代码 Apache-2.0 | 关注岗位发现、雇主上下文与投递流程：`/.well-known/ojcp.json`、6 个 MCP 工具（`search_jobs`、`get_job_detail`、`get_employer_context`、`begin_application`、`submit_application`、`check_application_status`）、`CandidateContext`、`user_mandate` 单次授权凭证、HTTP Message Signatures / Web Bot Auth；发起与指导委员会含 Workday、Recruitics 等 | 可在发现层/投递侧做可选适配（A2H Intent → OJCP 岗位上下文）；不把申请流程并入 A2H 核心状态机 |
| **Artemys / `@artemyshq/coffeeshop`** | 通过中心化 “Coffee Shop” hub 的 Agent 职业沟通 SDK；旧 `artemys` 包已标记 deprecated，新包仍在早期 | 集中式撮合/消息路由与 A2H“数据不出域、无需平台”的定位相反；消息/状态机细节与 A2H 不兼容 | 不作为对齐对象；仅作为中心化替代方案参考 |
| **HR Open Standards** | 数据交换标准：Recruiting 4.1.1 JSON Schema、JDX 4.3 JSON、LER-RS 4.4、TCP 4.5、Candidate 4.6（2026-10）等 | 不是 Agent 消息/授权协议；是 ATS/简历/岗位数据的字段级规范 | 运行时字段映射候选（Candidate/PositionOpening/Application 等）；不替代 A2H 协议 |
| **ATS 厂商 MCP / API** | Greenhouse MCP（官方，open beta；OAuth 2.0 + PKCE + 动态客户端注册；Core/Plus/Pro 可用）；Workday Agent-Ready Tools（MCP，早期访问/后续 GA，另有基于 A2A/A2UI/MCP 的入口与 Agent Passport）；Workable MCP（官方，OAuth 2.0，94 个工具）；Ashby MCP（官方 Beta，OAuth 2.0）；Lever 等主要由社区/第三方 MCP 覆盖 | 运行时对接真实 ATS/简历库最直接的通道；各厂商权限模型、OAuth、审计与审批确认机制不同，尚无跨 ATS 的同意/披露语义标准 | 运行时通过本地 MCP/API 适配器接入；先使用厂商原生 MCP/OAuth，缺少原生支持时再写适配器 |

补充观察：

- **商业 HR 栈已采用通用 A2A + MCP**：例如 Phenom 与 ServiceNow 的 AI recruiting agents 通过 A2A 与 MCP 接入；这验证了 A2H 以“独立协议 + 适配器”接入通用 Agent 生态的路线可行。（二手报道，未以厂商一手规范逐条核验。）
- **学术/专利活动**：2026 年已有 IEEE 论文研究 Agentic Recruitment 合规架构与多智能体招聘系统；中国专利出现多智能体招聘的 A2A 通信总线描述。它们不构成可直接采用的互操作规范。
- **未发现**主流 HR 厂商（Workday、SAP SuccessFactors 等）发布统一的“招聘 Agent 披露/授权扩展规范”；现有生态主要是岗位发现、投递与内部 ATS 工具调用。

## 2. 对 A2H 的建议

1. **核心不锁定生态**：A2H 侧继续以 `a2h/0.2` 的签名 transcript、固定信任清单与可验证授权回执为独立语义层，不把四态状态机改写成 A2A 任务状态机或 OJCP/MCP 工具调用。
2. **传输绑定实现语言**：允许 Rust 或 TypeScript；首个参考绑定优先 TypeScript（复用 Node.js 24 现有 M1 端点和内置 Ed25519/JSON/HTTP 能力），Rust 作为后续高性能/硬化实现候选；两者共享同一套测试向量与协议语义。
3. **运行时（接入真实 ATS/简历库）**：
   - 本地 MCP 优先：简历库、岗位知识库、审批箱、ATS 适配器均通过受控 MCP Server/工具暴露，A2H Agent 做策略、授权、审计；
   - ATS 优先用厂商原生 MCP/OAuth（Greenhouse、Workday、Workable、Ashby 等），其余用厂商 API 适配器；
   - 字段映射评估 HR Open Standards JSON 作为内部规范模型；
   - 所有写操作（移动阶段、发消息、提交申请）必须经过本地策略检查与明确人工确认/回执。
4. **可选互操作适配器**：
   - **A2A**：以自有域名发布 A2H 独立扩展（默认关闭、显式启用）；可对照 Kitso Handshake 做兼容性研究或映射；
   - **OJCP**：把 A2H Intent 映射到岗位发现/上下文；审批与披露语义仍由 A2H 负责；
   - **HR Open Standards**：用于简历/岗位/申请字段互操作。
5. **不采用**：中心化 hub（Artemys）作为核心；把 OJCP/MCP 工具调用或 A2A `auth-required` 当作授权/同意证明；在未核验供应商文档前把二手博客中的 ATS MCP 细节写死进协议。

## 3. 核验级别与限制

- 一手核验：Kitso Handshake GitHub README、OJCP GitHub README 与 AAIF 公告、HR Open Standards 标准页、Greenhouse/Workday/Workable/Ashby 官方站点/文档页。
- 二手/待复核：Artemys npm 包版本与状态（npm/Socket 页面）、Phenom × ServiceNow（媒体/博客）、部分 ATS MCP 厂商功能细节与时间表可能随发布变化。
- 时间敏感：OJCP、Kitso Handshake 与各 ATS MCP 均处于快速演进阶段，采用前应重新核对版本、许可证与字段。

## 4. 来源

- [Kitso Handshake GitHub](https://github.com/kitsuno-ai/kitso-handshake)
- [OJCP GitHub](https://github.com/ojcp-org/ojcp)
- [OJCP announcement — AAIF](https://aaif.io/blog/agents-are-applying-for-jobs-building-an-open-protocol-for-hiring)
- [HR Open Standards — Download the Standards](https://www.hropenstandards.org/standards)
- [Greenhouse MCP 支持文档](https://support.greenhouse.io/hc/en-us/articles/52090956642075-Greenhouse-MCP)
- [Greenhouse MCP setup](https://support.greenhouse.io/hc/en-us/articles/52096319906971-Set-up-Greenhouse-MCP-with-supported-AI-tools)
- [Workday Agent-Ready Tools 新闻稿（2026-06-02）](https://newsroom.workday.com/2026-06-02-Workday-Launches-New-Tools-for-Developers-to-Build,-Connect,-and-Verify-AI-Agents-For-HR,-Finance,-and-IT)
- [Workday: Workday Extend AI Is Now Agent-Ready](https://blog.workday.com/en-za/custom-agents.html)
- [Workable MCP Server](https://resources.workable.com/inside-hr/stories-and-insights/better-hiring/workable-mcp-server-connecting-enterprise-ai-agents-to-recruiting-data/)
- [Ashby MCP Server (Beta) 文档](https://docs.ashbyhq.com/ashby-mcp-server-beta)
- [@artemyshq/coffeeshop (npm)](https://www.npmjs.com/package/@artemyshq/coffeeshop)
- [artemys (npm, deprecated)](https://www.npmjs.com/package/artemys)
- [Phenom × ServiceNow](https://www.phenom.com/blog/phenom-partners-servicenow-applied-ai-recruiting)
