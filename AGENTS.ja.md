# A2H Agent クイックスタート

[中文](AGENTS.md) | [English](AGENTS.en.md) | [Français](AGENTS.fr.md) | [Deutsch](AGENTS.de.md) | [日本語](AGENTS.ja.md)

本ファイルは、Claude Code や Codex などのコーディング Agent がリポジトリの入口として利用するためのものです。目的は、追加の人手による説明なしに、本リポジトリをインストールし、ベースライン環境を確認し、指定された GitHub issue に従って変更と検証を完了できるようにすることです。

## エンジニアリング上のハード制約（既定で適用）

1. **高凝集**：1 つのモジュールは 1 つの変更理由だけを担います。新規ファイルが 500 行を超える場合、またはエンコード/検証/IO が混在する場合は先に分割します。
2. **低結合**：プロトコルコアは CLI/HTTP/ストレージ/トランスポートのアダプタを import してはなりません。依存は単方向かつ非循環に限ります。
3. **狭いインターフェース**：既定では非公開とします。公開エクスポートは呼び出し側に必要な最小限のみに留め、`__all__` はテストのスナップショットで固定します。
4. **深い実装**：複雑なロジックは内部に留めます。外部には意味が単一でテストしやすいファサードだけを公開します。
5. **単一の情報源**：仕様と Schema がドキュメントとコードを駆動します。重複定義には自動の整合性テストが必須です。
6. **境界での fail-closed**：外部入力はまず検証します。未知の値、不正な署名、期限切れ/リプレイは一律に拒否します。リソースには上限を設けます。
7. **テストファースト**：振る舞いを変える場合は、先に失敗するテストを書き、次に実装し、最後に `sh scripts/check` で全体の受け入れ検証を実行します。v0.1/M1/v0.2 の互換性は後退させません。

完全な説明と現在の負債一覧は [`docs/engineering-principles.md`](docs/engineering-principles.md) を参照してください。

- リポジトリ：`https://github.com/WangYuBo/a2h-protocol.git`
- デフォルトブランチ：`main`
- プロジェクト固有の規約：あわせて [`CLAUDE.md`](CLAUDE.md) を参照してください
- プロトコル仕様：[`docs/protocol.md`](docs/protocol.md)（英語の参考訳：[`docs/protocol.en.md`](docs/protocol.en.md)）；v0.2 ドラフト：[`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)
- M1 のオフライン直結フロー：[`docs/m1.md`](docs/m1.md)、[`docs/decisions/m1.md`](docs/decisions/m1.md)

## 1. 環境要件

- Python 3.12 以降
- [`uv`](https://docs.astral.sh/uv/)
- Node.js 24 と npm
- 任意：`gh` CLI（GitHub issue の閲覧と操作に使用）

現在このリポジトリは PyPI や npm に公開されていません。ソースから直接インストールして実行してください。

## 2. リポジトリの取得と依存関係のインストール

```sh
git clone https://github.com/WangYuBo/a2h-protocol.git
cd a2h-protocol

# 如需在独立分支工作（把 <BRANCH> 换成具体分支名）
git switch -c <BRANCH>

uv sync --frozen
npm ci
```

カレントディレクトリがすでにリポジトリ内にある場合は、先に `git status` を実行し、既存の未コミット変更を保持して、勝手に破棄しないでください。

## 3. 必読ドキュメント

少なくとも次を読んでください。

1. [`README.ja.md`](README.ja.md)：プロジェクトの目的、コマンド、リポジトリ構成。
2. [`CLAUDE.md`](CLAUDE.md)：変更規約、エラーコード、ライセンス制約。
3. [`docs/protocol.md`](docs/protocol.md)：v0.1 基本仕様本文（規範要件はここを基準とします）。
4. [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)：v0.2 ドラフト（署名付き transcript、信頼リスト、検証可能な認可レシート）。
5. [`docs/m1.md`](docs/m1.md) と [`docs/decisions/m1.md`](docs/decisions/m1.md)：M1 のオフライン直結フローと凍結インターフェース。
6. [`docs/roadmap.md`](docs/roadmap.md)：完了事項、現在のスコープ、決定待ちの問題。
7. タスクに関連するその他のドキュメント：`docs/architecture.md`、`docs/threat-model.md`、`docs/meta-review.md`、`docs/research/2026-12-agent-protocols.md`。

## 4. ベースライン検証コマンド

依存関係をインストールした後、まず次のコマンドを実行し、環境が正常であることを確認してから変更を始めてください。

```sh
npm run typecheck
npm test
uv run --offline python -m unittest discover -s tests
uv run --offline python conformance/m1/terminal.py
uv run --offline a2h validate examples/happy-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

`sh scripts/check` を直接実行することもできます。Python テスト、TypeScript チェック、M1 のターミナル受け入れ検証、サンプル検証、Markdown の相対リンクチェックを集約して実行します。

任意の追加確認：

```sh
uv run --offline a2h validate examples/minimal-path.jsonl
uv run --offline a2h validate examples/multi-session.jsonl
npm run demo
```

## 5. 変更規約（概要。完全な規則は `CLAUDE.md` を参照）

- ドキュメントは中国語、コードと識別子は英語で記述します。
- ワイヤーフォーマットを変更するときは、`schemas/`、`src/a2h/session.py`、`docs/protocol.md`、`docs/architecture.md`、テストを同時に更新します。
- 開示ルールを変更するときは、`CONTACT_NAMESPACE` / `HUMAN_ONLY_NAMESPACES`、`docs/protocol.md` 第 6 節、`docs/threat-model.md` の整合を確認します。新しいエラーコードにはテストが必須です。
- サンプルセッションを変更するときは `src/a2h/demo.py` を変更し、サンプルファイルを同期します。`examples/happy-path.jsonl` は `a2h demo --jsonl` と一致していなければなりません。
- メッセージ型を追加するときは、payload schema、`constants.MESSAGE_TYPES`、バリデータ、ドキュメント、テストを同期します。
- テストには標準ライブラリの `unittest` を使用し、`pytest` は導入しません。
- 既存のエラーコードはテストのアサーションの一部です（`ProtocolError.code`）。変更前に `tests/test_protocol.py` を確認してください。
- 明示的な許可がない限り、`LICENSE` を変更したり差し替えたりせず、リモートリポジトリへ `git push` もしないでください。
- issue で明示的に要求されていない限り、`a2h/0.1` や M1 のプロトコル意味論、および既存テストの期待値を変更しないでください。

## 6. GitHub issue を処理する手順

1. issue の全文を読み、受け入れ基準、非目標、関連ファイルを列挙します：
   ```sh
   gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol
   ```
   または `https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>` を開きます。
2. 変更前に、ベースライン検証コマンドが通ることを確認します。
3. リポジトリの規約に従って実装します。タスクに関連するファイルだけを変更し、無関係なコードを勝手にリファクタリングしないでください。
4. 完了後、影響を受けるテストとベースライン検証コマンドを再実行します。
5. 報告します：変更したファイル、実装概要、各受け入れ基準に対応する証拠、テスト結果、未解決の問題。

## 7. コピー可能なプロンプトテンプレート（中国語）

次のブロック全体を Claude Code や Codex などの Agent に渡し、`<ISSUE_NUMBER>` と `<BRANCH>` を置き換えてください：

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

## 8. コピー可能なプロンプトテンプレート（英語）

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
