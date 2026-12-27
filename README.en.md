# A2H · Agent-to-Hiring Protocol

[中文](README.md) | [English](README.en.md) | [Français](README.fr.md) | [Deutsch](README.de.md) | [日本語](README.ja.md)

> Let companies and candidates find a suitable working relationship directly and quickly. Both parties decide their own screening criteria and disclosure scope, retaining portable data and the right to exit. The protocol does not depend on any single recruiting platform and does not require buying exposure, unlocking contact details, or paying a matchmaking commission.

## Try a Direct Connection Between the Two Parties First

[**M1 Operator Guide**](docs/m1.md) · [Protocol Decisions](docs/decisions/m1.md) · [Joint Acceptance Review](docs/reviews/m1.md)

Use Node.js 24 and run the following commands from the repository root. No account, network service, or model key is required.

```sh
npm run demo
npm run candidate -- --help
npm run recruiter -- --help
```

The two independent TypeScript endpoints first verify onsite attendance requirements; the recruiter then quotes first. The candidate locally evaluates whether the budget is acceptable and decides for themselves whether to disclose their expected range. The demo uses fictional data and simulated approvals. The standalone approval CLI requires interactive confirmation. Python separately provides read-only signature verification.

M1 uses a separate experimental `a2h/0.2-m1` format covering bilateral compensation verification. The complete **`a2h/0.2`** draft ([specification](docs/protocol-v0.2.md), [signed examples](examples/v02/README.md)) adds signed transcripts, a fixed trust list, and verifiable authorization receipts on top of the v0.1 pre-commitment semantics:

```sh
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
```

The following sections describe the basic v0.1 semantics.

**Status: v0.2 experimental draft (`a2h/0.2`) alongside the v0.1 baseline specification.** v0.2 adds Ed25519 message signatures, a `prev` hash chain, a fixed trust list, verifiable authorization receipts with `policy`/`human` key separation, and replay detection on top of v0.1's pre-commitment conversation semantics; it still stops at "mutual introduction", and high-commitment actions such as interviews, assessments, and offers are left to a future commitment layer. The code is hosted on [GitHub](https://github.com/WangYuBo/a2h-protocol). Conclusions and changes from the "meta, counter, void" review are in [`docs/meta-review.md`](docs/meta-review.md).

## Why This Protocol Is Needed

Both sides of hiring already have (or will soon have) their own Agents, databases, and knowledge bases. The question is not "can we send messages", but:

- **Resumes and job details should not require exchanging entire databases just to match.** Matching can be done locally on each side, exchanging only the minimum necessary conclusions and evidence.
- **"Free-form communication" would bypass human decisions.** Which information may be given and when contact details are exchanged must be constrained by explicit authorization and revocable disclosure.
- **Conversation is not commitment.** Saying "you can send me an email" in a chat must not be treated by an Agent as authorization; critical actions must leave an auditable consent record.
- **The two parties have no inherent trust.** What is needed is a replayable message sequence, idempotent retries, field-level authorization scopes, and expiration times, not a single free-text card.

A2H places the protocol at the application layer: it does not prescribe which model, database, vector store, or resume format to use; it specifies only **who may say what, disclose what, and do what under which conditions**.

## Architecture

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

Databases and knowledge bases always remain on their respective sides. The only publicly visible artifact is the coarse-grained **Intent** (intent card); field-level data flows in stages through `disclosure.request → disclosure.respond → evidence.share`. Disclosure and introduction are triggered on demand: once a match is accepted, the parties can converse directly without first exchanging any resume fields.

## Where v0.1 Sits on the Commitment Ladder

| Level | Protocol Artifact | Human Gate (v0.1) |
|---|---|---|
| Interest | Intent (discovery layer, outside the protocol) | Local policy checks PII |
| Match | `match.propose` / `match.respond` | May be automatic |
| Disclosure | `disclosure.*` / `evidence.share` | `identity.*`, `compensation.*` MUST be `human`; `contact.*` is prohibited |
| Introduction | `introduce.*` / `contact.share` | `human` on both sides |
| Commitment | Interviews, assessments, offers, ... | Not defined; left to a future commitment layer |

## Core Design Decisions

| Decision | Meaning |
|---|---|
| Data does not leave its domain | Protocol messages do not carry entire resumes, job databases, or indexes; they carry only conclusions, structured claims, and local source references. |
| Match first, disclose later | A negotiating session exists only after `match.respond=accept`; disclosure must be authorized field by field, for a specific purpose, and with an expiration time, and may be skipped entirely. |
| Two levels of authorization | `policy` (automatic authorization by standing policy) and `human` (human approval receipt). Authorization for `identity.*` and `compensation.*` MUST be `human`. |
| A separate gate for contact details | `contact.*` cannot be obtained through general disclosure requests or grants; it can only go through `introduce.propose → introduce.respond → contact.share`, and introduction MUST be `human` on both sides. |
| Conversation is not authorization | `dialogue.message` never changes authorization or session state; every state change goes through an explicit message. |
| Silence means rejection | A proposal, disclosure request, or introduction proposal becomes invalid upon expiration and cannot be ratified retroactively; after expiration, the session can only be closed or a new proposal made. |
| Revocable | A disclosure grant can be revoked at any time with `disclosure.revoke`; no further disclosure is allowed after a session is closed. |
| A claim is not a fact | Every piece of evidence comes with its own source and proof level; the protocol itself does not "verify" any resume content. |
| Replayable | The reference validator replays messages in causal order and checks the state machine, receipt references, authorization scopes, and expiration times. |

## Quick Start

Requires Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```sh
uv sync
uv run a2h demo
uv run a2h validate examples/happy-path.jsonl
uv run a2h validate examples/minimal-path.jsonl
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json
uv run --offline python -m unittest discover -s tests -v
```

`a2h demo --jsonl` outputs the built-in example session as JSON Lines, and `examples/happy-path.jsonl` is generated from it. `examples/minimal-path.jsonl` shows the minimal path that involves no disclosure or introduction (match → dialogue → close). `a2h validate <file.jsonl> --json` outputs a machine-readable session summary. Exit codes: `0` for success, `1` for protocol or message format errors, `2` for file or usage errors.

## Let an Agent Install the Repository and Handle an Issue

Give the prompt templates in Sections 7 and 8 of [`AGENTS.en.md`](AGENTS.en.md) to a coding agent such as Claude Code or Codex, replace `<ISSUE_NUMBER>` and `<BRANCH>`, and the Agent can clone the repository, install dependencies, verify the baseline, and then modify code, add tests, and report results as required by the specified GitHub issue.

## Repository Structure

| Path | Contents |
|---|---|
| [`AGENTS.en.md`](AGENTS.en.md) | General Agent entry point: installation, required reading, baseline verification, modification conventions, and copy-paste prompt templates. See the language switcher at the top for English, French, German, and Japanese versions. |
| [`docs/protocol.md`](docs/protocol.md) | Normative v0.1 specification: objects, messages, state machine, authorization, and security requirements. English reference translation: [`docs/protocol.en.md`](docs/protocol.en.md). |
| [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md) | v0.2 draft: signed transcripts, fixed trust list, verifiable authorization receipts, error codes, and limits. |
| [`docs/architecture.md`](docs/architecture.md) | Architecture, deployment modes (Direct / Relay / Portable), and the sequence of a complete session. |
| [`docs/meta-review.md`](docs/meta-review.md) | Positioning corrections, vulnerability fixes, and boundaries from the "meta, counter, void" review. |
| [`docs/threat-model.md`](docs/threat-model.md) | Threat model: which issues v0.1 addresses and which are only on the roadmap. |
| [`docs/roadmap.md`](docs/roadmap.md) | Full roadmap: completed items, next engineering tasks, and open questions awaiting a decision. |
| [`docs/policy-and-approval.md`](docs/policy-and-approval.md) | API and boundaries of the pre-send disclosure policy checker and the local approval receipt reference module. |
| [`docs/transport-simulator.md`](docs/transport-simulator.md) | API, semantics, and boundaries of the in-memory/HTTP transport binding simulator (not a production transport binding). |
| [`docs/research/2026-12-agent-protocols.md`](docs/research/2026-12-agent-protocols.md) | 2026-12 inter-Agent protocol research: selection among A2A/MCP/AP2/UCP and recommendations for A2H (including raw workflow artifacts). |
| [`docs/research/2026-12-recruiting-agent-ecosystem.md`](docs/research/2026-12-recruiting-agent-ecosystem.md) | 2026-12 recruiting Agent ecosystem research: Kitso Handshake, OJCP, HR Open Standards, and ATS MCP integration. |
| [`schemas/`](schemas/) | JSON Schema 2020-12: v0.1 `envelope`, `intent`, and 11 payloads; signed rows, trust lists, receipts, and v0.2 payloads under `v0.2/`. |
| [`src/a2h/`](src/a2h/) | Reference implementation: schema validation, session replay validator, CLI, example generation, policy checker, approval receipts, transport simulator, and v0.2 signature/receipt verification (`v02.py`). |
| [`examples/`](examples/) | Fictional intent cards, v0.1 multi-scenario transcripts, and signed examples [`examples/v02/`](examples/v02/README.md). |
| [`conformance/`](conformance/) | Cross-implementation holdout cases for M1, and machine-readable structural and semantic test vectors for v0.1 ([`v01/vectors.json`](conformance/v01/vectors.json)). |
| [`tests/`](tests/) | Unit tests, test-vector replay, deterministic fuzzing, and policy, approval, and transport tests. |

## v0.1 Boundaries

**Defined**: intent cards; 11 message types (match proposal/response, disclosure request/grant/denial/revocation, evidence sharing, dialogue, introduction proposal/response, contact sharing, and session close); a four-state session machine (`proposed → negotiating → introduced → closed`); field selectors and authorization scopes; `contact.*` excluded from general disclosure, with `identity.*`/`compensation.*` requiring human authorization; and a reference validator. v0.1 is a **pre-commitment** protocol; a completed session may stop at `closed`, or at `introduced` for handoff to offline processes or a future commitment layer.

**Not defined**: **commitment-layer** actions such as interviews, assessments, and offers (to be designed separately later); Agent discovery and registries, transport and end-to-end encryption, signatures and identity authentication, human-approval UIs and credential verification, match ranking algorithms, multi-level agency (headhunters/outsourcing), and dispute handling and compliance processes. These are intentionally left to future versions or transport bindings; see [`docs/roadmap.md`](docs/roadmap.md).

## Roadmap

See [`docs/roadmap.md`](docs/roadmap.md) for the complete roadmap and open questions.

- **Completed (M1)**: offline verification of working conditions between two directly connected parties; see the [M1 Operator Guide](docs/m1.md).
- **Completed (v0.1 engineering)**: JSON Schema test vectors and deterministic fuzzing; complete multi-scenario examples (match decline, disclosure decline, revocation, expiration, multi-session); machine-readable error objects; a transport binding simulator; a pre-send policy checker and approval receipt reference module; the English specification ([`docs/protocol.en.md`](docs/protocol.en.md)).
- **Completed (v0.2 draft)**: `a2h/0.2` signed transcripts and `prev` hash chain, a fixed trust list (`message`/`human`/`policy` key separation), verifiable authorization receipts (scope/purpose/subject hash/validity binding, receipt and nonce replay detection), an offline verifier and `a2h verify-v02`, and signed examples and tests. See [`docs/protocol-v0.2.md`](docs/protocol-v0.2.md).
- **Next phase (direction set)**: implement a runtime that can connect to real ATS/resume databases; prioritize TypeScript for the first transport binding (Rust as an optional implementation); do not lock into a single ecosystem, and integrate with A2A/MCP/OJCP and ATS vendor MCP/APIs through an adapter layer. See [`docs/research/2026-12-recruiting-agent-ecosystem.md`](docs/research/2026-12-recruiting-agent-ecosystem.md) for the ecosystem research.
- **Still needed before a real pilot**: trusted `sent_at`, domain/PKI identity and online key directories, a discovery-layer protocol and anti-spam, end-to-end encryption and metadata protection; the interview/assessment/offer commitment layer remains deferred.
- **Future research topics**: the interview/assessment/offer commitment layer, proof of deletion and revocation, multi-principal delegation chains, matching fairness, and metadata protection.

The following items await a decision by the project owner: target deployment jurisdictions and compliance baselines, an approach to trusted time/relay/end-to-end encryption, and the priority of the runtime's first ATS/resume databases and field mappings.

## When Not to Use A2H

| Scenario | Better-Fit System | Reason |
|---|---|---|
| Highly trusting parties (internal transfers, collaborations among acquaintances) | Direct communication + contract/email confirmation | Protocol structuring overhead exceeds the benefit |
| Low-value, high-volume, mass-application hiring | Recruiting platforms / ATS screening | The cost of bilateral negotiation and human approval is too high |
| Neither party is willing to disclose any fields to the other | Trusted neutral matchmaking, private set intersection (PSI) / secure multi-party computation | A2H does not provide zero-knowledge matching |
| Regulatory audit and anti-discrimination evidence are the core requirements | Compliant recruiting systems + independent audits | A2H does not verify fairness or replace legal processes |
| Only one-time form collection is needed | Structured application forms | No session state machine or authorization chain is needed |

A2H also does not require both parties to have always-online Agents: a transcript is a portable JSON Lines document that can be handed over via email, an ATS, or manual upload, and either party can independently validate it with `a2h validate`. See [`docs/architecture.md`](docs/architecture.md) for details.

## License

Copyright 2026 WangYuBo. This project is licensed under the [Apache License 2.0](LICENSE); see [NOTICE](NOTICE) for details.
