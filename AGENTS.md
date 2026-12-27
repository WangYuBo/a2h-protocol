# A2H Agent Quickstart

[中文](AGENTS.md) | [English](AGENTS.en.md) | [Français](AGENTS.fr.md) | [Deutsch](AGENTS.de.md) | [日本語](AGENTS.ja.md)

本文件供 Claude Code、Codex 等 coding agent 作为仓库入口使用。目标：无需额外人工解释，即可安装本仓库、确认基线环境，并按指定 GitHub issue 完成修改与验证。

## 工程硬约束（默认执行）

1. **高内聚**：一个模块只承担一个变化原因；新文件 > 500 行或同时混有编码/校验/IO 时先拆分。
2. **低耦合**：协议核心不得 import CLI/HTTP/存储/传输适配器；依赖只能单向、无环。
3. **窄接口**：默认私有；公共导出只保留调用方必需的最小集合，`__all__` 由测试快照。
4. **深实现**：复杂逻辑留在内部；对外只暴露语义单一、易测试的门面。
5. **单一事实来源**：规范/Schema 驱动文档与代码；重复定义必须有自动一致性测试。
6. **边界 fail-closed**：外部输入先校验；未知值、非法签名、过期/重放一律拒绝；资源设上限。
7. **测试先行**：改行为先写失败测试，再实现，最后跑 `sh scripts/check` 全量验收；不回退 v0.1/M1/v0.2 兼容性。

完整说明与当前债务表见 [`docs/engineering-principles.md`](docs/engineering-principles.md)。

- 仓库：`https://github.com/WangYuBo/a2h-protocol.git`
- 默认分支：`main`
- 项目特定约定：同时阅读 [`CLAUDE.md`](CLAUDE.md)
- 协议规范：[`docs/protocol.md`](docs/protocol.md)（英文参考译本：[`docs/protocol.en.md`](docs/protocol.en.md)）；v0.2 草案：[`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)
- M1 离线直连流程：[`docs/m1.md`](docs/m1.md)、[`docs/decisions/m1.md`](docs/decisions/m1.md)

## 1. 环境要求

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/)
- Node.js 24 与 npm
- 可选：`gh` CLI（用于读取和操作 GitHub issue）

当前仓库尚未发布到 PyPI 或 npm；请直接从源码安装并运行。

## 2. 获取仓库与安装依赖

```sh
git clone https://github.com/WangYuBo/a2h-protocol.git
cd a2h-protocol

# 如需在独立分支工作（把 <BRANCH> 换成具体分支名）
git switch -c <BRANCH>

uv sync --frozen
npm ci
```

如果当前目录已经在仓库中，先执行 `git status`，保留已有未提交改动，不要随意丢弃。

## 3. 必读文档

至少阅读：

1. [`README.md`](README.md)：项目目标、命令与仓库结构；
2. [`CLAUDE.md`](CLAUDE.md)：修改约定、错误码与许可约束；
3. [`docs/protocol.md`](docs/protocol.md)：v0.1 基础规范正文（规范性要求以此为准）；
4. [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)：v0.2 草案（签名 transcript、信任清单与可验证授权回执）；
5. [`docs/m1.md`](docs/m1.md) 与 [`docs/decisions/m1.md`](docs/decisions/m1.md)：M1 离线直连流程与冻结接口；
6. [`docs/roadmap.md`](docs/roadmap.md)：已完成事项、当前范围与待拍板问题；
7. 与任务相关的其他文档：`docs/architecture.md`、`docs/threat-model.md`、`docs/meta-review.md`、`docs/research/2026-12-agent-protocols.md`。

## 4. 基线验收命令

安装依赖后先运行以下命令，确认环境正常再开始修改：

```sh
npm run typecheck
npm test
uv run --offline python -m unittest discover -s tests
uv run --offline python conformance/m1/terminal.py
uv run --offline a2h validate examples/happy-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

也可以直接运行 `sh scripts/check`：它会聚合 Python 测试、TypeScript 检查、M1 终端验收、示例校验与 Markdown 相对链接检查。

可选补充：

```sh
uv run --offline a2h validate examples/minimal-path.jsonl
uv run --offline a2h validate examples/multi-session.jsonl
npm run demo
```

## 5. 修改约定（摘要，完整规则见 `CLAUDE.md`）

- 文档用中文，代码与标识符用英文。
- 改线格式时同步更新 `schemas/`、`src/a2h/session.py`、`docs/protocol.md`、`docs/architecture.md` 与测试。
- 改披露规则时检查 `CONTACT_NAMESPACE` / `HUMAN_ONLY_NAMESPACES`、`docs/protocol.md` 第 6 节与 `docs/threat-model.md`；新增错误码必须有测试。
- 改示例会话时改 `src/a2h/demo.py` 并同步示例文件；`examples/happy-path.jsonl` 必须与 `a2h demo --jsonl` 一致。
- 新增消息类型时同步 payload schema、`constants.MESSAGE_TYPES`、校验器、文档与测试。
- 测试使用标准库 `unittest`，不引入 `pytest`。
- 已有错误码是测试断言的一部分（`ProtocolError.code`），修改前先看 `tests/test_protocol.py`。
- 未经明确许可不要修改或更换 `LICENSE`，也不要 `git push` 到远程仓库。
- 不改变 `a2h/0.1` 或 M1 的协议语义与现有测试预期，除非 issue 明确要求。

## 6. 处理 GitHub issue 的流程

1. 读取 issue 全文，列出验收标准、非目标与涉及文件：
   ```sh
   gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol
   ```
   或打开 `https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>`。
2. 在修改前确认基线验收命令通过。
3. 按仓库约定实现；只改与任务相关的文件，不顺手重构无关代码。
4. 完成后重新运行受影响测试与基线验收命令。
5. 汇报：改动文件、实现摘要、每条验收标准对应的证据、测试结果、未解决问题。

## 7. 可复制 Prompt 模板（中文）

把下面的整段内容交给 Claude Code、Codex 等 Agent；替换 `<ISSUE_NUMBER>` 与 `<BRANCH>` 即可：

```text
你要在一个干净的本地工作区完成 A2H 协议仓库的安装、基线验证，并解决 GitHub issue #<ISSUE_NUMBER>：
https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>

仓库：https://github.com/WangYuBo/a2h-protocol.git
默认分支：main

步骤：
1. 若当前目录不是该仓库，执行：
   git clone https://github.com/WangYuBo/a2h-protocol.git
   cd a2h-protocol
   git switch -c <BRANCH>
   如果当前已在仓库中，先执行 git status，保留已有未提交改动，不要随意丢弃。
2. 阅读 AGENTS.md、CLAUDE.md、README.md、docs/m1.md、docs/decisions/m1.md、docs/protocol.md、docs/protocol-v0.2.md、docs/roadmap.md，了解仓库结构、验收命令和修改约定。
3. 安装依赖并确认基线环境通过：
   npm ci
   npm run typecheck
   npm test
   uv sync --frozen
   uv run --offline python -m unittest discover -s tests
   uv run --offline python conformance/m1/terminal.py
   uv run --offline a2h validate examples/happy-path.jsonl
   uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
4. 执行 `gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol` 读取 issue 全文，列出验收标准与非目标。
5. 按 issue 要求实现修改：
   - 文档用中文，代码与标识符用英文；
   - 测试使用标准库 unittest，不引入 pytest；
   - 不改变 a2h/0.1 或 M1 的协议语义与现有测试预期；
   - 改线格式/披露规则/示例/消息类型时同步更新 schema、校验器、文档和测试。
6. 完成后重新运行受影响测试及基线验收命令，报告：改动文件、实现摘要、每条验收标准的对应证据、测试结果与未解决问题。

约束：
- 除非我明确要求，不要自动 git push 或创建 PR；
- 未经明确许可不要修改或更换 LICENSE；
- 遇到需要产品决策的歧义先停下来问我。
```

## 8. Copy-Paste Prompt Template (English)

```text
Set up the A2H protocol repository in a clean workspace, verify the baseline, and resolve GitHub issue #<ISSUE_NUMBER>:
https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>

Repository: https://github.com/WangYuBo/a2h-protocol.git
Default branch: main

Steps:
1. If you are not already in the repository, run:
   git clone https://github.com/WangYuBo/a2h-protocol.git
   cd a2h-protocol
   git switch -c <BRANCH>
   If you are already in the repository, run git status first and preserve any uncommitted changes.
2. Read AGENTS.md, CLAUDE.md, README.md, docs/m1.md, docs/decisions/m1.md, docs/protocol.md, docs/protocol-v0.2.md, and docs/roadmap.md to learn the structure, validation commands, and modification conventions.
3. Install dependencies and verify the baseline:
   npm ci
   npm run typecheck
   npm test
   uv sync --frozen
   uv run --offline python -m unittest discover -s tests
   uv run --offline python conformance/m1/terminal.py
   uv run --offline a2h validate examples/happy-path.jsonl
   uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
4. Read the full issue with `gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol`, then list its acceptance criteria and non-goals.
5. Implement the issue following the repository conventions:
   - Write documentation in Chinese; use English for code and identifiers;
   - Use the standard-library unittest framework; do not add pytest;
   - Do not change a2h/0.1 or M1 protocol semantics or existing test expectations;
   - Update schemas, validator, docs, and tests together when changing wire format, disclosure rules, examples, or message types.
6. Re-run affected tests and baseline checks, then report changed files, implementation summary, evidence for each acceptance criterion, test results, and remaining questions.

Constraints:
- Do not git push or create a PR unless explicitly asked;
- Do not add a LICENSE without explicit permission;
- Stop and ask before making product decisions on ambiguous requirements.
```
