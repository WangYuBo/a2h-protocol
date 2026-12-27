# A2H Agent-Schnellstart

[中文](AGENTS.md) | [English](AGENTS.en.md) | [Français](AGENTS.fr.md) | [Deutsch](AGENTS.de.md) | [日本語](AGENTS.ja.md)

Diese Datei dient Coding-Agents wie Claude Code und Codex als Repository-Einstieg. Ziel: das Repository ohne zusätzliche manuelle Erklärung installieren, die Baseline-Umgebung bestätigen und Änderungen sowie Verifikation gemäß dem angegebenen GitHub-Issue abschließen.

## Harte Engineering-Vorgaben (standardmäßig anzuwenden)

1. **Hohe Kohäsion**: Ein Modul hat nur einen Änderungsgrund; neue Dateien mit über 500 Zeilen oder mit gemischter Kodierung/Validierung/IO zuerst aufteilen.
2. **Geringe Kopplung**: Der Protokollkern darf keine CLI/HTTP/Speicher/Transport-Adapter importieren; Abhängigkeiten dürfen nur unidirektional und azyklisch sein.
3. **Schmale Schnittstellen**: Standardmäßig privat; öffentliche Exporte nur in der minimalen, von Aufrufern benötigten Menge, und `__all__` wird per Test-Snapshot festgeschrieben.
4. **Tiefe Implementierung**: Komplexe Logik bleibt intern; nach außen nur eine semantisch eindeutige, leicht testbare Fassade exponieren.
5. **Single Source of Truth**: Spezifikation/Schema steuert Dokumentation und Code; doppelte Definitionen müssen automatische Konsistenztests haben.
6. **Fail-closed an Grenzen**: Externe Eingaben zuerst validieren; unbekannte Werte, ungültige Signaturen sowie abgelaufene/wiedergespielte Eingaben stets ablehnen; Ressourcen begrenzen.
7. **Test-first**: Für Verhaltensänderungen zuerst einen fehlschlagenden Test schreiben, dann implementieren und abschließend `sh scripts/check` für die vollständige Abnahme ausführen; keine Regression der Kompatibilität mit v0.1/M1/v0.2.

Die vollständige Erläuterung und die aktuelle Schuldentabelle stehen in [`docs/engineering-principles.md`](docs/engineering-principles.md).

- Repository: `https://github.com/WangYuBo/a2h-protocol.git`
- Standardbranch: `main`
- Projektspezifische Konventionen: Bitte zusätzlich [`CLAUDE.md`](CLAUDE.md) lesen
- Protokollspezifikation: [`docs/protocol.md`](docs/protocol.md) (englische Referenzübersetzung: [`docs/protocol.en.md`](docs/protocol.en.md)); v0.2-Entwurf: [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md)
- M1-Ablauf für die Offline-Direktverbindung: [`docs/m1.md`](docs/m1.md), [`docs/decisions/m1.md`](docs/decisions/m1.md)

## 1. Umgebungsanforderungen

- Python 3.12+
- [`uv`](https://docs.astral.sh/uv/)
- Node.js 24 und npm
- Optional: `gh` CLI (zum Lesen und Bearbeiten von GitHub-Issues)

Das Repository ist derzeit weder auf PyPI noch auf npm veröffentlicht; bitte direkt aus dem Quellcode installieren und ausführen.

## 2. Repository beziehen und Abhängigkeiten installieren

```sh
git clone https://github.com/WangYuBo/a2h-protocol.git
cd a2h-protocol

# 如需在独立分支工作（把 <BRANCH> 换成具体分支名）
git switch -c <BRANCH>

uv sync --frozen
npm ci
```

Befindet sich das aktuelle Verzeichnis bereits im Repository, zuerst `git status` ausführen, vorhandene nicht committete Änderungen bewahren und nicht vorschnell verwerfen.

## 3. Pflichtlektüre

Mindestens lesen:

1. [`README.de.md`](README.de.md): Projektziele, Befehle und Repository-Struktur;
2. [`CLAUDE.md`](CLAUDE.md): Änderungsregeln, Fehlercodes und Lizenzauflagen;
3. [`docs/protocol.md`](docs/protocol.md): die v0.1-Basisspezifikation (maßgeblich für normative Anforderungen);
4. [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md): der v0.2-Entwurf (signierte Transkripte, Vertrauenslisten und verifizierbare Autorisierungsbelege);
5. [`docs/m1.md`](docs/m1.md) und [`docs/decisions/m1.md`](docs/decisions/m1.md): M1-Ablauf für die Offline-Direktverbindung und eingefrorene Schnittstellen;
6. [`docs/roadmap.md`](docs/roadmap.md): erledigte Punkte, aktueller Umfang und offene Entscheidungsfragen;
7. Weitere aufgabenbezogene Dokumente: `docs/architecture.md`, `docs/threat-model.md`, `docs/meta-review.md`, `docs/research/2026-12-agent-protocols.md`.

## 4. Befehle zur Baseline-Prüfung

Nach der Installation der Abhängigkeiten zunächst die folgenden Befehle ausführen und bestätigen, dass die Umgebung einwandfrei ist, bevor Änderungen beginnen:

```sh
npm run typecheck
npm test
uv run --offline python -m unittest discover -s tests
uv run --offline python conformance/m1/terminal.py
uv run --offline a2h validate examples/happy-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

Alternativ kann direkt `sh scripts/check` ausgeführt werden: Es bündelt die Python-Tests, die TypeScript-Prüfungen, die Abnahme des M1-Terminals, die Beispielvalidierung und die Prüfung relativer Markdown-Links.

Optionale Ergänzungen:

```sh
uv run --offline a2h validate examples/minimal-path.jsonl
uv run --offline a2h validate examples/multi-session.jsonl
npm run demo
```

## 5. Änderungsregeln (Zusammenfassung, vollständige Regeln siehe `CLAUDE.md`)

- Dokumentation auf Chinesisch, Code und Bezeichner auf Englisch.
- Bei Änderungen am Wire-Format gemeinsam `schemas/`, `src/a2h/session.py`, `docs/protocol.md`, `docs/architecture.md` und die Tests aktualisieren.
- Bei Änderungen an Offenlegungsregeln `CONTACT_NAMESPACE` / `HUMAN_ONLY_NAMESPACES`, Abschnitt 6 von `docs/protocol.md` und `docs/threat-model.md` auf Konsistenz prüfen; neue Fehlercodes müssen getestet werden.
- Bei Änderungen an Beispielsitzungen `src/a2h/demo.py` anpassen und die Beispieldateien synchronisieren; `examples/happy-path.jsonl` muss mit `a2h demo --jsonl` übereinstimmen.
- Bei neuen Nachrichtentypen Payload-Schema, `constants.MESSAGE_TYPES`, Validator, Dokumentation und Tests gemeinsam aktualisieren.
- Tests verwenden die Standardbibliothek `unittest`; kein `pytest` hinzufügen.
- Bestehende Fehlercodes sind Teil der Testzusicherungen (`ProtocolError.code`); vor Änderungen zuerst `tests/test_protocol.py` prüfen.
- Ohne ausdrückliche Genehmigung weder `LICENSE` ändern oder austauschen noch `git push` in ein Remote-Repository ausführen.
- Die Protokollsemantik von `a2h/0.1` oder M1 und bestehende Testerwartungen nicht ändern, es sei denn, das Issue fordert dies ausdrücklich.

## 6. Ablauf zur Bearbeitung eines GitHub-Issues

1. Das Issue vollständig lesen und Abnahmekriterien, Nicht-Ziele sowie betroffene Dateien auflisten:
   ```sh
   gh issue view <ISSUE_NUMBER> --repo WangYuBo/a2h-protocol
   ```
   oder `https://github.com/WangYuBo/a2h-protocol/issues/<ISSUE_NUMBER>` öffnen.
2. Vor Änderungen bestätigen, dass die Baseline-Prüfbefehle erfolgreich durchlaufen.
3. Gemäß den Repository-Konventionen implementieren; nur aufgabenbezogene Dateien ändern und keinen Code außerhalb der Aufgabe nebenbei refaktorisieren.
4. Nach Abschluss die betroffenen Tests und die Baseline-Prüfbefehle erneut ausführen.
5. Berichten: geänderte Dateien, Implementierungszusammenfassung, Nachweis für jedes Abnahmekriterium, Testergebnisse und offene Fragen.

## 7. Kopierbare Prompt-Vorlage (Chinesisch)

Den folgenden Textblock vollständig an Agents wie Claude Code oder Codex übergeben; lediglich `<ISSUE_NUMBER>` und `<BRANCH>` ersetzen:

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

## 8. Kopierbare Prompt-Vorlage (Englisch)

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
