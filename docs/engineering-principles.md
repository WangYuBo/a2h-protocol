# 工程原则与自动检查

本文件是 A2H 仓库的完整工程原则说明。每次开发默认只需要记住 `CLAUDE.md` / `AGENTS.md` 顶部的 **7 条工程硬约束**；本页提供解释、反例、阈值与对应的自动检查。原则靠短规则触发，执行靠测试与脚本兜底，而不是靠记忆大段文字。

## 1. 七条硬约束（速查）

| # | 约束 | 触发条件 → 动作 | 自动检查 |
|---|---|---|---|
| 1 | 高内聚 | 新文件 > 500 行，或同一模块混合编码/校验/IO/CLI → 先拆分；已有大模块只允许在债务表内冻结增长 | `tests/test_architecture.py::ModuleSizeTests` |
| 2 | 低耦合 | 核心模块要 import CLI/HTTP/传输/存储 → 改为注入接口或放到边缘层 | `tests/test_architecture.py::ImportBoundaryTests` |
| 3 | 窄接口 | 想从模块导出新名字 → 只导出外部调用方必需的最小集合，并更新 API 快照 | `tests/test_architecture.py::PublicApiTests` |
| 4 | 深实现 | 调用方需要了解内部细节才能用 → 把复杂性收进模块，只保留语义单一的门面函数 | 评审 + 单元测试断言可观察行为 |
| 5 | 单一事实来源 | 发现 Schema/常量/错误码有第二份拷贝 → 改为引用或新增一致性测试 | `tests/test_architecture.py::SchemaConsistencyTests`、`tests/test_v02.py` |
| 6 | 边界 fail-closed | 收到外部 JSON/PEM/HTTP 请求/文件 → 边界先校验；未知值、非法签名、过期/重放拒绝；限制资源大小 | `tests/test_fuzz.py`、`tests/test_v02.py`、`tests/test_errors.py` |
| 7 | 测试先行 | 要改变行为 → 先写失败测试，再实现，最后运行 `sh scripts/check`；不得回退 v0.1/M1/v0.2 兼容性 | `scripts/check` |

## 2. 分层与依赖方向

```text
edges/adapters:  cli.py, transport.py, __main__.py, demo.py
        │  (只能依赖核心；核心不得反向依赖)
core:            constants.py, errors.py, schema.py, session.py,
                 approval.py, policy.py, v02.py, m1_verify.py
```

- `tests/test_architecture.py` 用 AST 解析检查：核心模块不得 import `cli`、`transport`、`http.*`、`urllib.*`、`socket`、`argparse` 等适配器/IO 库。
- 内部模块依赖必须无环；新增依赖时先判断方向，避免 `session` ↔ `v02` 之类的循环。
- `constants.py` 与 `errors.py` 是基础模块，不应反向依赖业务模块。

## 3. 模块大小与当前债务

- 新模块上限：**500 行**（`src/a2h/` 下 `.py` 文件）。
- 已有超过上限的模块登记在 `tests/test_architecture.py` 的债务表中，冻结当前上限；超过上限需拆分，或在债务表中显式登记并说明拆分计划。
- 当前需要优先拆分的大模块：
  - `src/a2h/v02.py`：规范 JSON、Schema 加载、信任清单、回执、验证耦合在一起；建议按职责拆成 `v02/canonical.py`、`schemas.py`、`trust.py`、`receipts.py`、`transcript.py`，由 `v02/__init__.py` 提供窄门面。
  - `src/a2h/policy.py`、`approval.py`、`transport.py`、`session.py`、`demo.py`：超过 500 行，后续按“值对象 / 规则 / IO 适配 / 示例数据”分离。

## 4. 单一事实来源

- 规范与 Schema 是权威来源：`docs/protocol.md`、`docs/protocol-v0.2.md` 与 `schemas/`；代码服从它们。
- v0.2 中 `receipt` 的 `$defs` 目前在 `receipt.schema.json` 与 3 个修改过的 payload Schema 中各有一份拷贝；`tests/test_architecture.py` 强制它们完全一致，避免静默漂移。后续应改为共享 `$ref` 或构建期生成。
- v0.2 中未改动的 8 个 payload Schema 应与 v0.1 保持一致（同样有测试检查）；任何有意分叉必须显式更新测试与文档。
- 错误码是契约（`ProtocolError.code`）；新增错误码时必须同时有测试和文档。

## 5. 边界 fail-closed 清单

在接触外部输入的模块中逐项检查：

- [ ] 先校验类型/结构/长度/枚举，再进行业务逻辑
- [ ] 非法签名、未知密钥用途、重复 `kid`、重复公钥一律拒绝
- [ ] 时间字段按 RFC 3339 校验；回执/消息过期与重放按协议拒绝
- [ ] 规范化 JSON 逐字节比较；拒绝浮点数、不安全整数、未知字段
- [ ] 对文件、HTTP 请求体、密钥数量、行数/长度设置上限与超时
- [ ] 错误信息不泄露私钥、完整个人数据或内部路径

## 6. 测试先行与验收入口

改行为的最短闭环：

1. 写一个会失败的测试（正例 + 至少一个反例/边界条件）；
2. 实现最小改动；
3. 运行 `sh scripts/check`：Python 单元测试/架构测试、TypeScript typecheck/test、M1 终端验收、v0.1/v0.2 示例校验、Markdown 相对链接检查。

提交前自问 5 个问题：

1. 这个改动是否给某个模块增加了新的变化原因？需要拆吗？
2. 是否让核心依赖了边缘层，或引入了循环依赖？
3. 公共 API 是否只增加了必需的名字？
4. 有没有重复的 Schema/常量/错误码？一致性测试在哪？
5. 负例测试与全量验收跑过了吗？

## 7. 与 LLM 协作的约定

- 常驻上下文只保留 7 条硬约束；详细原则按需读取本文件。
- 新 Agent 先读 `AGENTS.md` / `CLAUDE.md`，完成前必须运行 `sh scripts/check`。
- 修改架构边界、公共 API 快照或债务表时，必须在提交说明中说明原因；不要把检查改松来通过测试。
