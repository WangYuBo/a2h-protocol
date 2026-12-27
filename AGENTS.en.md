# A2H Agent Quickstart

[中文](AGENTS.md) | [English](AGENTS.en.md) | [Français](AGENTS.fr.md) | [Deutsch](AGENTS.de.md) | [日本語](AGENTS.ja.md)

This file serves as the repository entry point for coding agents such as Claude Code and Codex. Goal: install this repository, confirm the baseline environment, and complete modifications and verification for a specified GitHub issue without additional human explanation.

## Engineering Hard Constraints (Default)

1. **High cohesion**: A module has only one reason to change; split first if a new file exceeds 500 lines or mixes encoding/validation/IO.
2. **Low coupling**: The protocol core must not import CLI/HTTP/storage/transport adapters; dependencies must be unidirectional and acyclic.
3. **Narrow interfaces**: Private by default; public exports retain only the minimal set required by callers, and `__all__` is snapshotted by tests.
4. **Deep implementation**: Keep complex logic inside; expose only a single-purpose, easily testable facade to the outside.
5. **Single source of truth**: Specification/Schema drives documentation and code; duplicate definitions must have automated consistency tests.
6. **Fail-closed boundaries**: Validate external input first; always reject unknown values, invalid signatures, and expired/replayed input; set resource limits.
7. **Test-first**: To change behavior, write a failing test first, then implement, and finally run `sh scripts/check` for full verification; do not regress v0.1/M1/v0.2 compatibility.

For the full explanation and current debt table, see [`docs/engineering-principles.md`](docs/engineering-principles.md).

- Repository: `https://github.com/WangYuBo/a2h-protocol.git`
- Default branch: `main`
- Project-specific conventions: also read [`CLAUDE.md`](CLAUDE.md)
- Protocol specification: [`docs/protocol.md`](docs/protocol.md) (English reference translation: [`docs/protocol.en.md`](docs/protocol.en.md)); v0.2 draft: [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)
- M1 offline direct-connection workflow: [`docs/m1.md`](docs/m1.md), [`docs/decisions/m1.md`](docs/decisions/m1.md)

## 1. Environment Requirements

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/)
- Node.js 24 and npm
- Optional: `gh` CLI (for reading and managing GitHub issues)

The repository has not yet been published to PyPI or npm; install and run it directly from source.

## 2. Get the Repository and Install Dependencies

```sh
git clone https://github.com/WangYuBo/a2h-protocol.git
cd a2h-protocol

# 如需在独立分支工作（把 <BRANCH> 换成具体分支名）
git switch -c <BRANCH>

uv sync --frozen
npm ci
```

If the current directory is already inside the repository, first run `git status`, preserve existing uncommitted changes, and do not discard them casually.

## 3. Required Reading

Read at least the following:

1. [`README.en.md`](README.en.md): project goals, commands, and repository structure;
2. [`CLAUDE.md`](CLAUDE.md): modification conventions, error codes, and license constraints;
3. [`docs/protocol.md`](docs/protocol.md): the v0.1 base specification (normative requirements are defined here);
4. [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md): the v0.2 draft (signed transcripts, trust lists, and verifiable authorization receipts);
5. [`docs/m1.md`](docs/m1.md) and [`docs/decisions/m1.md`](docs/decisions/m1.md): the M1 offline direct-connection workflow and frozen interfaces;
6. [`docs/roadmap.md`](docs/roadmap.md): completed items, current scope, and open questions awaiting a decision;
7. Other task-relevant documents: `docs/architecture.md`, `docs/threat-model.md`, `docs/meta-review.md`, `docs/research/2026-12-agent-protocols.md`.

## 4. Baseline Verification Commands

After installing dependencies, run the following commands first to confirm that the environment is working before starting modifications:

```sh
npm run typecheck
npm test
uv run --offline python -m unittest discover -s tests
uv run --offline python conformance/m1/terminal.py
uv run --offline a2h validate examples/happy-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

Alternatively, run `sh scripts/check` directly: it aggregates the Python tests, TypeScript checks, M1 terminal acceptance, example validation, and Markdown relative link checks.

Optional additions:

```sh
uv run --offline a2h validate examples/minimal-path.jsonl
uv run --offline a2h validate examples/multi-session.jsonl
npm run demo
```

## 5. Modification Conventions (Summary; see `CLAUDE.md` for the full rules)

- Write documentation in Chinese; use English for code and identifiers.
- When changing the wire format, update `schemas/`, `src/a2h/session.py`, `docs/protocol.md`, `docs/architecture.md`, and the tests together.
- When changing disclosure rules, check `CONTACT_NAMESPACE` / `HUMAN_ONLY_NAMESPACES` against Section 6 of `docs/protocol.md` and `docs/threat-model.md`; new error codes must have tests.
- When changing the example session, modify `src/a2h/demo.py` and update the example files accordingly; `examples/happy-path.jsonl` must match `a2h demo --jsonl`.
- When adding a message type, update the payload schema, `constants.MESSAGE_TYPES`, the validator, documentation, and tests together.
- Tests use the standard-library `unittest`; do not introduce `pytest`.
- Existing error codes are part of test assertions (`ProtocolError.code`); check `tests/test_protocol.py` before changing them.
- Do not modify or replace `LICENSE` without explicit permission, and do not `git push` to the remote repository.
- Do not change the protocol semantics of `a2h/0.1` or M1, or existing test expectations, unless the issue explicitly requires it.

## 6. Workflow for Handling a GitHub Issue

1. Read the full issue and list its acceptance criteria, non-goals, and affected files:
   ```sh
   gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol
   ```
   Or open `https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>`.
2. Confirm that the baseline verification commands pass before making changes.
3. Implement according to the repository conventions; only change files relevant to the task, and do not refactor unrelated code along the way.
4. When done, re-run the affected tests and the baseline verification commands.
5. Report: changed files, implementation summary, evidence corresponding to each acceptance criterion, test results, and unresolved issues.

## 7. Copy-Paste Prompt Template (Chinese)

Give the entire block below to an Agent such as Claude Code or Codex; replace `<ISSUE_NUMBER>` and `<BRANCH>`:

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
