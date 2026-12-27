# a2h-protocol

通用 Agent 快速开始与可复制 prompt 模板见 [AGENTS.md](AGENTS.md)。

## 工程硬约束（默认执行）

1. **高内聚**：一个模块只承担一个变化原因；新文件 > 500 行或同时混有编码/校验/IO 时先拆分（已有大模块见 [`docs/engineering-principles.md`](docs/engineering-principles.md) 债务表）。
2. **低耦合**：协议核心不得 import CLI/HTTP/存储/传输适配器；依赖只能单向、无环。
3. **窄接口**：默认私有；公共导出只保留调用方必需的最小集合，`__all__` 由测试快照。
4. **深实现**：复杂逻辑留在内部；对外只暴露语义单一、易测试的门面。
5. **单一事实来源**：规范/Schema 驱动文档与代码；重复定义必须有自动一致性测试。
6. **边界 fail-closed**：外部输入先校验；未知值、非法签名、过期/重放一律拒绝；资源设上限。
7. **测试先行**：改行为先写失败测试，再实现，最后跑全量验收（`scripts/check`）；不回退 v0.1/M1/v0.2 兼容性。

详细解释、反例与检查映射见 [`docs/engineering-principles.md`](docs/engineering-principles.md)。

M1 双端交付见 docs/m1.md 和 docs/decisions/m1.md。两端 TypeScript engine 必须独立；单行 Schema 位于 src/a2h/m1/row.schema.json。用 npm ci、npm run typecheck、npm test、npm run demo 与下列 Python 回归命令验收。许可证：Apache-2.0（见 LICENSE）。

A2H（Agent-to-Hiring）协议：规范、JSON Schema 与参考校验器。文档用中文，代码与标识符用英文。

## 常用命令

```sh
uv sync
uv run a2h demo
uv run a2h validate examples/happy-path.jsonl
uv run --offline python -m unittest discover -s tests -v
```

## 结构

- `docs/protocol.md`：v0.1 规范正文（规范性要求看这里）；`docs/protocol.en.md` 是 v0.1 英文参考译本；`docs/protocol-v0.2.md` 是 `a2h/0.2` 草案规范。
- `docs/meta-review.md`：用「元反空」重审的记录；修订定位或边界前先读它。
- `docs/transport-simulator.md`、`docs/policy-and-approval.md`：传输模拟器与策略/审批参考模块说明。
- `schemas/`：线格式的唯一机器可读来源；v0.1 的 `envelope.schema.json` + `payloads/<type>.schema.json` + `intent.schema.json`；v0.2 在 `schemas/v0.2/`（`row.schema.json`、`receipt.schema.json`、`trust.schema.json`、`payloads/`、`intent.schema.json`）。
- `src/a2h/schema.py`：Schema 与时间/意图校验；`session.py`：按因果顺序回放 transcript 的语义校验器；`v02.py`：v0.2 签名行、信任清单、授权回执与离线验证；`demo.py`：固定的虚构示例；`cli.py`：CLI。
- `src/a2h/transport.py`：内存/HTTP loopback 传输模拟器（不改变 Schema/会话语义）；`policy.py`：发送前披露策略检查器；`approval.py`：本地 Ed25519 人工审批回执参考模块。
- `src/a2h/constants.py` 定义协议级字段保护：`contact` 命名空间禁止进入通用披露，`identity`/`compensation` 授权必须是 `human`。
- `examples/happy-path.jsonl` 由 `uv run a2h demo --jsonl` 生成，测试会比对二者一致；`examples/minimal-path.jsonl` 由测试回放校验；拒绝/撤回/过期/多会话示例与 `examples/README.md` 对应；`examples/v02/` 是签名示例（`a2h verify-v02` 校验）。
- `conformance/v01/vectors.json`：v0.1 结构与语义测试向量；`tests/test_fuzz.py`：确定性模糊测试。
- `tests/`：标准库 `unittest`，不引入 pytest。

## 修改约定

- 改线格式：同时更新 `schemas/`、`src/a2h/session.py`、`docs/protocol.md`、`docs/architecture.md` 相关示例和测试。
- 改披露规则：检查 `CONTACT_NAMESPACE` / `HUMAN_ONLY_NAMESPACES` 与 `docs/protocol.md` 第 6 节、`docs/threat-model.md` 是否一致；新增错误码要有测试。
- 改示例会话：改 `src/a2h/demo.py`，重新生成 `examples/happy-path.jsonl`；改 `minimal-path.jsonl` 需保持可由 `a2h validate` 回放。
- 新增消息类型：加 payload schema、`constants.MESSAGE_TYPES`、校验器处理函数与文档；保持 `envelope.schema.json` 的 `type` 枚举同步。
- 错误码是测试断言的一部分（`ProtocolError.code`），修改前先看 `tests/test_protocol.py`。
- 未经明确许可不要修改或更换 `LICENSE`，也不要推送到远程仓库。
