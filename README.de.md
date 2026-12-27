# A2H · Agent-to-Hiring Protocol

[中文](README.md) | [English](README.en.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [日本語](README.ja.md)

> Unternehmen und Jobsuchende sollten direkt und schnell eine passende Arbeitsbeziehung zueinander finden. Beide Seiten legen ihre Filterkriterien und ihren Offenlegungsumfang selbst fest und behalten übertragbare Daten sowie ihr Recht auf Ausstieg. Das Protokoll ist nicht von einer einzelnen Recruiting-Plattform abhängig und verlangt weder gekaufte Sichtbarkeit noch das Freischalten von Kontaktdaten oder eine Vermittlungsprovision.

## Zuerst die direkte Verbindung beider Seiten ausprobieren

[**M1-Anleitung**](docs/m1.md) · [Protokollentscheidungen](docs/decisions/m1.md) · [Gemeinsame Abnahme](docs/reviews/m1.md)

Verwenden Sie Node.js 24 und führen Sie die folgenden Befehle im Repository-Stammverzeichnis aus. Es werden weder ein Konto noch Online-Dienste oder Modellschlüssel benötigt.

```sh
npm run demo
npm run candidate -- --help
npm run recruiter -- --help
```

Zwei unabhängige TypeScript-Endpunkte gleichen zunächst die Präsenzanforderungen ab; danach gibt die Recruiter-Seite zuerst ein Angebot ab. Die Kandidatenseite prüft lokal, ob das Budget passt, und entscheidet selbst, ob sie ihre Gehaltsvorstellung offenlegt. Die Demo verwendet fiktive Daten und simulierte Genehmigungen. Die separate Genehmigungs-CLI erfordert eine interaktive Bestätigung. Python bietet zusätzlich eine schreibgeschützte Signaturprüfung.

M1 verwendet das separate experimentelle Format `a2h/0.2-m1`, das den beidseitigen Gehaltsabgleich abdeckt. Der vollständige **`a2h/0.2`**-Entwurf ([Spezifikation](docs/protocol-v0.2.md), [signierte Beispiele](examples/v02/README.md)) ergänzt die Pre-Commitment-Semantik von v0.1 um ein signiertes Transcript, eine feste Vertrauensliste und verifizierbare Autorisierungsbelege:

```sh
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

Die folgenden Abschnitte beschreiben die grundlegende v0.1-Semantik.

**Status: experimenteller v0.2-Entwurf (`a2h/0.2`) parallel zur grundlegenden v0.1-Spezifikation.** v0.2 ergänzt die Pre-Commitment-Gesprächssemantik von v0.1 um Ed25519-Nachrichtensignaturen, eine `prev`-Hashkette, eine feste Vertrauensliste, verifizierbare Autorisierungsbelege mit `policy`/`human`-Schlüsseltrennung und Replay-Erkennung; es endet weiterhin bei der „gegenseitigen Vorstellung“, und Aktionen mit hoher Verbindlichkeit wie Interviews, Assessments und Offers bleiben der späteren Commitment-Ebene vorbehalten. Der Code wird auf [GitHub](https://github.com/WangYuBo/a2h-protocol) gehostet. Ergebnisse und Änderungen der erneuten Prüfung nach der Methode „Meta – Gegenprobe – Systemwechsel“ stehen in [`docs/meta-review.md`](docs/meta-review.md).

## Warum dieses Protokoll nötig ist

Beide Seiten des Recruitings verfügen bereits (oder demnächst) über eigene Agents, Datenbanken und Wissensbasen. Die Frage lautet nicht „Kann man Nachrichten senden?“, sondern:

- **Lebensläufe und Stellendetails sollten für ein Matching nicht als ganze Datenbestände ausgetauscht werden.** Das Matching kann lokal auf jeder Seite erfolgen; ausgetauscht werden nur die minimal notwendigen Schlussfolgerungen und Nachweise.
- **„Freier Nachrichtenaustausch“ kann menschliche Entscheidungen umgehen.** Welche Informationen weitergegeben werden dürfen und wann Kontaktdaten ausgetauscht werden, muss durch ausdrückliche Autorisierungen und widerrufbare Offenlegungsregeln gebunden sein.
- **Dialog ist keine Zusage.** Ein „Du kannst mir gerne eine E-Mail schicken“ im Chat darf der Agent nicht als Autorisierung werten; kritische Aktionen müssen prüfbare Einwilligungsnachweise hinterlassen.
- **Zwischen den beiden Seiten besteht kein natürliches Vertrauen.** Erforderlich sind eine replaybare Nachrichtenfolge, idempotente Wiederholungen, feldgenaue Autorisierungsbereiche und Ablaufzeiten statt einer Freitextkarte.

A2H verortet das Protokoll auf der Anwendungsebene: Es schreibt weder ein Modell noch eine Datenbank, Vektordatenbank oder ein Lebenslauf-Format vor, sondern nur, **wer unter welchen Bedingungen was sagen, was offenlegen und was tun darf**.

## Architektur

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

Die Datenbanken und Wissensbasen bleiben stets auf der jeweiligen Seite. Öffentlich sichtbar ist nur das grobkörnige **Intent (die Intent-Karte)**; Daten auf Feldebene fließen schrittweise über `disclosure.request → disclosure.respond → evidence.share`. Offenlegung und Vorstellung werden nur bei Bedarf ausgelöst: Nach Annahme eines Matchings kann direkt ein Dialog stattfinden, ohne dass zuvor Lebenslauf-Felder ausgetauscht werden müssen.

## Einordnung von v0.1 in der Commitment-Leiter

| Ebene | Protokollelemente | Menschliche Freigabehürde (v0.1) |
|---|---|---|
| Aufmerksamkeit | Intent (Entdeckungsschicht, außerhalb des Protokolls) | Lokale Policy-Prüfung auf PII |
| Matching | `match.propose` / `match.respond` | Automatisch möglich |
| Offenlegung | `disclosure.*` / `evidence.share` | `identity.*`, `compensation.*` erfordern `human`; `contact.*` ausgeschlossen |
| Vorstellung | `introduce.*` / `contact.share` | `human` auf beiden Seiten |
| Commitment | Interviews, Assessments, Offers … | Nicht definiert; bleibt der späteren Commitment-Ebene vorbehalten |

## Zentrale Designentscheidungen

| Entscheidung | Bedeutung |
|---|---|
| Daten verlassen die eigene Domäne nicht | In Protokollnachrichten werden weder vollständige Lebensläufe noch Stellenbestände oder Indizes übertragen; übertragen werden nur Schlussfolgerungen, strukturierte Aussagen und lokale Quellenverweise. |
| Erst Matching, dann Offenlegung | Eine Verhandlungssitzung entsteht erst nach `match.respond=accept`; eine Offenlegung muss feldweise, zweckgebunden und mit Frist autorisiert werden und kann auch vollständig unterbleiben. |
| Zweistufige Autorisierung | `policy` (automatische Autorisierung durch eine dauerhafte Richtlinie) und `human` (menschlicher Genehmigungsbeleg). Autorisierungen für `identity.*` und `compensation.*` müssen `human` sein. |
| Eigenes Gate für Kontaktdaten | `contact.*` kann nicht über allgemeine Offenlegungsanfragen oder -freigaben bezogen werden, sondern nur über `introduce.propose → introduce.respond → contact.share`; die Vorstellung erfordert auf beiden Seiten `human`. |
| Dialog ist keine Autorisierung | `dialogue.message` ändert niemals Autorisierungen oder den Sitzungszustand; alle Zustandsänderungen erfolgen über explizite Nachrichten. |
| Schweigen bedeutet Ablehnung | Vorschläge, Offenlegungsanfragen und Vorstellungsvorschläge werden bei Ablauf ungültig und können nicht nachträglich anerkannt werden; nach Ablauf bleiben nur das Schließen der Sitzung oder ein neuer Vorschlag. |
| Widerrufbar | Offenlegungsfreigaben können jederzeit per `disclosure.revoke` widerrufen werden; nach dem Schließen der Sitzung ist keine Offenlegung mehr zulässig. |
| Aussage ist nicht gleich Tatsache | Jeder Nachweis enthält Quelle und Nachweisstufe; das Protokoll selbst „verifiziert“ keine Lebenslaufinhalte. |
| Replaybar | Der Referenzvalidator spielt Nachrichten in kausaler Reihenfolge ab und prüft Zustandsautomat, Belegverweise, Autorisierungsumfang und Ablaufzeiten. |

## Schnellstart

Erforderlich sind Python 3.12+ und [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run a2h demo
uv run a2h validate examples/happy-path.jsonl
uv run a2h validate examples/minimal-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
uv run --offline python -m unittest discover -s tests -v
```

`a2h demo --jsonl` gibt die integrierte Beispielsitzung als JSON Lines aus; daraus wird `examples/happy-path.jsonl` erzeugt. `examples/minimal-path.jsonl` zeigt den minimalen Pfad ohne jede Offenlegung und Vorstellung (Matching → Dialog → Schließen). `a2h validate <file.jsonl> --json` gibt eine maschinenlesbare Sitzungszusammenfassung aus. Exit-Codes: `0` erfolgreich, `1` Protokoll- oder Nachrichtenformfehler, `2` Datei- oder Nutzungsfehler.

## Agenten mit Installation und Issue-Bearbeitung beauftragen

Übergeben Sie die Prompt-Vorlagen aus Abschnitt 7 und 8 von [`AGENTS.de.md`](AGENTS.de.md) an Coding-Agents wie Claude Code oder Codex. Nach dem Ersetzen von `<ISSUE_NUMBER>` und `<BRANCH>` kann der Agent das Repository klonen, Abhängigkeiten installieren, die Baseline prüfen und gemäß den Anforderungen des angegebenen GitHub-Issues Code ändern, Tests ergänzen und die Ergebnisse berichten.

## Repository-Struktur

| Pfad | Inhalt |
|---|---|
| [`AGENTS.de.md`](AGENTS.de.md) | Allgemeiner Agent-Einstieg: Installation, Pflichtlektüre, Baseline-Prüfung, Änderungsregeln und kopierbare Prompt-Vorlagen. Englische, französische, deutsche und japanische Versionen siehe Sprachumschalter am Dokumentanfang. |
| [`docs/protocol.md`](docs/protocol.md) | v0.1-Spezifikation: Objekte, Nachrichten, Zustandsautomat, Autorisierung, Sicherheitsanforderungen. Englische Referenzübersetzung: [`docs/protocol.en.md`](docs/protocol.en.md). |
| [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md) | v0.2-Entwurf: signiertes Transcript, feste Vertrauensliste, verifizierbare Autorisierungsbelege, Fehlercodes und Grenzen. |
| [`docs/architecture.md`](docs/architecture.md) | Architektur, Bereitstellungsformen (Direktverbindung/Relay/portabel) und Ablauf einer vollständigen Sitzung. |
| [`docs/meta-review.md`](docs/meta-review.md) | Positionskorrekturen, Lückenbehebungen und Grenzen aus der erneuten Prüfung nach „Meta – Gegenprobe – Systemwechsel“. |
| [`docs/threat-model.md`](docs/threat-model.md) | Bedrohungsmodell: Welche Probleme v0.1 bereits abdeckt und welche nur auf der Roadmap stehen. |
| [`docs/roadmap.md`](docs/roadmap.md) | Vollständige Roadmap: erledigte Punkte, nächste Engineering-Aufgaben und offene Entscheidungsfragen. |
| [`docs/policy-and-approval.md`](docs/policy-and-approval.md) | API und Grenzen des Prüfers für Offenlegungsrichtlinien vor dem Versand sowie des Referenzmoduls für lokale Genehmigungsbelege. |
| [`docs/transport-simulator.md`](docs/transport-simulator.md) | API, Semantik und Grenzen des Simulators für In-Memory-/HTTP-Transportbindungen (keine Produktions-Transportbindung). |
| [`docs/research/2026-12-agent-protocols.md`](docs/research/2026-12-agent-protocols.md) | Untersuchung zu Agent-zu-Agent-Protokollen vom Dezember 2026: Auswahl und Vergleich von A2A/MCP/AP2/UCP sowie Empfehlungen für A2H (einschließlich der ursprünglichen Workflow-Artefakte). |
| [`docs/research/2026-12-recruiting-agent-ecosystem.md`](docs/research/2026-12-recruiting-agent-ecosystem.md) | Untersuchung zum Ökosystem der Recruiting-Agents vom Dezember 2026: Kitso Handshake, OJCP, HR Open Standards und ATS-MCP-Integration. |
| [`schemas/`](schemas/) | JSON Schema 2020-12: `envelope`, `intent` und 11 Payloads für v0.1; signierte Zeilen, Vertrauenslisten, Belege und v0.2-Payloads unter `v0.2/`. |
| [`src/a2h/`](src/a2h/) | Referenzimplementierung: Schema-Validierung, Validator für Sitzungs-Replays, CLI, Beispielgenerierung, Richtlinienprüfer, Genehmigungsbelege, Transport-Simulator und v0.2-Signatur-/Belegprüfung (`v02.py`). |
| [`examples/`](examples/) | Fiktive Intent-Karten, v0.1-Transcripts für mehrere Szenarien und signierte Beispiele [`examples/v02/`](examples/v02/README.md). |
| [`conformance/`](conformance/) | Implementierungsübergreifende Holdout-Testfälle für M1 sowie maschinenlesbare Struktur- und Semantik-Testvektoren für v0.1 ([`v01/vectors.json`](conformance/v01/vectors.json)). |
| [`tests/`](tests/) | Unit-Tests, Testvektor-Replays, deterministisches Fuzzing sowie Tests für Richtlinien, Genehmigungen und Transport. |

## Grenzen von v0.1

**Definiert**: Intent-Karte; 11 Nachrichtentypen (Matching-Vorschlag/-Antwort, Offenlegungsanfrage/-freigabe/-ablehnung/-widerruf, Nachweis-Weitergabe, Dialog, Vorstellungsvorschlag/-Antwort, Weitergabe von Kontaktdaten, Sitzung schließen); Sitzungsautomat mit vier Zuständen (`proposed → negotiating → introduced → closed`); Feldselektoren und Autorisierungsumfang; `contact.*` ist von der allgemeinen Offenlegung ausgeschlossen, `identity.*`/`compensation.*` erfordern eine menschliche Autorisierung; Referenzvalidator. v0.1 ist ein **Pre-Commitment**-Protokoll: Der Abschlusszustand kann `closed` sein oder bei `introduced` verbleiben und an Offline-Prozesse oder die spätere Commitment-Ebene übergeben werden.

**Nicht definiert**: Aktionen der **Commitment-Ebene** wie Interviews, Assessments und Offers (werden später separat entworfen); Agent-Entdeckung und -Registry, Transportschicht und Ende-zu-Ende-Verschlüsselung, Signaturen und Identitätsauthentifizierung, Benutzeroberflächen und Prüfung von Berechtigungsnachweisen für menschliche Genehmigungen, Matching-Ranking-Algorithmen, mehrstufige Vermittlung (Headhunter/Outsourcing), Streitbeilegung und Compliance-Prozesse. Diese Themen sind bewusst späteren Versionen oder Transportbindungen vorbehalten; siehe [`docs/roadmap.md`](docs/roadmap.md).

## Roadmap

Die vollständige Roadmap und offene Fragen stehen in [`docs/roadmap.md`](docs/roadmap.md).

- **Abgeschlossen (M1)**: Offline-Abgleich der Arbeitsbedingungen über eine Direktverbindung zwischen beiden Seiten; siehe [M1-Anleitung](docs/m1.md).
- **Abgeschlossen (v0.1-Engineering)**: JSON-Schema-Testvektoren und deterministisches Fuzzing; vollständige Beispiele für mehrere Szenarien (Matching-Ablehnung, Offenlegungsablehnung, Widerruf, Ablauf, mehrere Sitzungen); maschinenlesbare Fehlerobjekte; Transportbindungs-Simulator; Richtlinienprüfer vor dem Versand und Referenzmodul für Genehmigungsbelege; englischsprachige Spezifikation ([`docs/protocol.en.md`](docs/protocol.en.md)).
- **Abgeschlossen (v0.2-Entwurf)**: signiertes `a2h/0.2`-Transcript und `prev`-Hashkette; feste Vertrauensliste (`message`/`human`/`policy`-Schlüsseltrennung); verifizierbare Autorisierungsbelege (Bindung von Umfang/Zweck/Subjekt-Hash/Gültigkeit, Replay-Erkennung von Belegen und Nonces); Offline-Validator und `a2h verify-v02`; signierte Beispiele und Tests. Siehe [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md).
- **Nächste Phase (Richtung festgelegt)**: eine Runtime implementieren, die an echte ATS/Lebenslauf-Datenbanken angebunden werden kann; für die erste Transportbindung TypeScript priorisieren (Rust als optionale Implementierung); sich nicht auf ein einzelnes Ökosystem festlegen, sondern über eine Adapterschicht an A2A/MCP/OJCP sowie MCP/APIs von ATS-Anbietern anbinden. Die Ökosystemstudie steht in [`docs/research/2026-12-recruiting-agent-ecosystem.md`](docs/research/2026-12-recruiting-agent-ecosystem.md).
- **Vor einem echten Pilot noch zu ergänzen**: vertrauenswürdiges `sent_at`, Domänen-/PKI-Identität und Online-Schlüsselverzeichnis, Discovery-Protokoll und Anti-Spam, Ende-zu-Ende-Verschlüsselung und Metadatenschutz; die Commitment-Ebene für Interviews, Assessments und Offers bleibt weiter zurückgestellt.
- **Weitere Forschungsthemen**: Commitment-Ebene für Interviews/Assessments/Offers, Nachweise für Löschung und Widerruf, Delegationsketten mit mehreren Beteiligten, Matching-Fairness und Metadatenschutz.

Die folgenden Punkte warten noch auf eine Entscheidung des Projektinhabers: Ziel-Rechtsordnungen und Compliance-Baselines für den Einsatz, ein Konzept für vertrauenswürdige Zeit, Relay und Ende-zu-Ende-Verschlüsselung sowie die Priorität der ersten ATS-/Lebenslauf-Datenbanken und Feldzuordnungen für die Runtime.

## Wann A2H nicht geeignet ist

| Szenario | Geeigneteres System | Grund |
|---|---|---|
| Parteien mit hohem gegenseitigem Vertrauen (interne Versetzungen, Zusammenarbeit mit Bekannten) | Direkte Kommunikation + Bestätigung per Vertrag/E-Mail | Der Strukturierungsaufwand des Protokolls übersteigt den Nutzen |
| Geringwertige, hochvolumige Rekrutierung mit Massenbewerbungen | Recruiting-Plattform / ATS-Filterung | Der Aufwand für beidseitige Verhandlungen und menschliche Genehmigungen ist zu hoch |
| Beide Seiten wollen keinerlei Felder offenlegen | Vertrauenswürdige neutrale Vermittlung, Private Set Intersection (PSI) / Secure Multi-Party Computation | A2H bietet kein Zero-Knowledge-Matching |
| Regulatorische Prüfung und Diskriminierungsnachweise im Mittelpunkt | Konformes Recruiting-System + unabhängige Prüfung | A2H prüft keine Fairness und ersetzt keine rechtlichen Verfahren |
| Nur einmalige Formularerfassung erforderlich | Strukturiertes Bewerbungsformular | Kein Sitzungsautomat und keine Autorisierungskette erforderlich |

A2H setzt auch nicht voraus, dass beide Seiten einen dauerhaft online verfügbaren Agenten betreiben: Das Transcript ist ein portables JSON-Lines-Dokument, das per E-Mail, ATS oder manuellen Upload übergeben und von jeder Seite unabhängig mit `a2h validate` geprüft werden kann. Siehe [`docs/architecture.md`](docs/architecture.md).

## Lizenz

Copyright 2026 WangYuBo. Dieses Projekt steht unter der [Apache License 2.0](LICENSE); Einzelheiten siehe [NOTICE](NOTICE).
