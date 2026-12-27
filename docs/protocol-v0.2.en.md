# A2H Protocol Specification v0.2 (Experimental Draft)

> This is an English reference translation of [docs/protocol-v0.2.md](protocol-v0.2.md) and applies to `a2h/0.2`. If there is any ambiguity between the English and Chinese versions, the Chinese original and `schemas/v0.2/` prevail. For the v0.1 English reference translation, see [`protocol.en.md`](protocol.en.md).

This page defines **`a2h/0.2`**: building on the pre-commitment session semantics of [v0.1](protocol.md), it adds a **signed portable transcript**, a **pinned key trust manifest**, and **verifiable authorization receipts**. Commitment-layer actions such as interviews, assessments, and offers remain out of scope for this version.

- **Protocol identifier**: `a2h/0.2`
- **Status**: Experimental draft (Draft). Fields, state machine, and rules may change without preserving compatibility.
- **English reference translation**: [`protocol-v0.2.en.md`](protocol-v0.2.en.md) (this file); for the v0.1 English reference translation, see [`protocol.en.md`](protocol.en.md).
- **Normative terms**: MUST / MUST NOT / SHOULD / SHOULD NOT / MAY are interpreted according to their usual meaning.
- **Accompanying artifacts**: `schemas/v0.2/` is the machine-readable definition of the `a2h/0.2` wire format; `src/a2h/v02.py` is the reference validator and signing helper module; `examples/v02/` contains fictional signed examples.
- **Relationship to previous versions**: `a2h/0.2` is **wire-incompatible** with `a2h/0.1` and M1's `a2h/0.2-m1`; messages, public keys, and validators MUST NOT be mixed. `a2h/0.2`'s `authorization.receipt` and M1's approval receipt are also different formats.

## 1. Scope

v0.2 covers the same four states (`proposed` → `negotiating` → `introduced` / `closed`), 11 message types, field selectors, and protocol-level field protections as v0.1:

- `contact.*` MUST NOT enter general disclosure; contact details can only go through `introduce.* → contact.share`.
- Disclosure authorization for `identity.*` and `compensation.*`, as well as `introduce.propose` and accepting `introduce.respond`, MUST use `mode="human"`.
- Dialogue (`dialogue.message`) never creates authorization, approval, or state transitions.

Except for the changes listed below, the clauses of the v0.1 specification ([`protocol.md`](protocol.md)) regarding Intent, message fields, state machine, field selectors, purpose limitation, withdrawal, and data lifecycle continue to apply, but identifiers and wire format follow this page. v0.2's `validate_transcript` semantic replay directly reuses the v0.1 session state machine implementation, replacing only the message validator and authorization receipt validation layer.

v0.2 still does **not** define: the commitment layer (interviews/assessments/offers), discovery-layer registries, production-grade transport bindings and trusted timestamps, online PKI/CA, end-to-end encryption, deletion proofs, matching algorithms, or fairness.

## 2. Canonical JSON and Signed Rows

### 2.1 Canonical JSON

Each `a2h/0.2` transcript row, signature header, authorization receipt, and signing input MUST use the same canonical JSON subset:

- Values may only be JSON objects, arrays, strings, `true`, `false`, `null`, and **safe integers** (absolute value ≤ 2^53−1).
- MUST NOT contain floating-point numbers, `NaN`, `Infinity`, or non-string object keys.
- Object keys are recursively sorted in ascending Unicode code point order; no extra whitespace; separators are `,` and `:`; strings output non-ASCII characters directly as UTF-8 (no `\uXXXX` escaping; only characters required by JSON are escaped).
- Each transcript row is encoded in UTF-8 and terminated by a single LF; MUST NOT contain CR or blank lines.
- The validator MUST re-canonicalize the parsed object to bytes and compare it byte-for-byte with the original row, rejecting on any mismatch (preventing multiple encodings of the same semantics).

Reference implementation: `a2h.v02.canonical_json`.

### 2.2 Signed Row (row)

Each line is an object:

```json
{
  "body": {
    "protocol": "a2h/0.2",
    "prev": "-",
    "id": "msg_001",
    "type": "match.propose",
    "session_id": "ses_demo_20261225_001",
    "from": {"agent_id": "https://agents.example/recruiter/demo-01", "role": "recruiter"},
    "to": {"agent_id": "https://agents.example/candidate/demo-01", "role": "candidate"},
    "sent_at": "2026-12-25T09:00:00Z",
    "idempotency_key": "idem_msg_001",
    "payload": {}
  },
  "sig": "<base64url(header)>..<base64url(signature)>"
}
```

- The `body` fields are the same as the v0.1 Envelope, plus `prev`; `protocol` is fixed as `"a2h/0.2"`; for the schema, see `schemas/v0.2/row.schema.json` (`$defs.body`).
- `payload` is validated according to `type` using `schemas/v0.2/payloads/<type>.schema.json`.
- `prev`: the first row is `"-"`; each subsequent row MUST equal the lowercase hexadecimal SHA-256 of the **canonical JSON bytes of the previous row** (excluding LF). It provides append-only ordering and tamper/missing-row detection, but does not constitute online consensus.

### 2.3 Message Signatures

`sig` is an Ed25519 detached-payload JWS-style signature:

1. The signature header (canonical JSON) is exactly `{"alg":"EdDSA","kid":"<key id>","typ":"a2h-v02-msg"}`;
2. `h = base64url(canonical_json(header))` (no `=` padding);
3. The signing input is the ASCII bytes `h + "." + base64url(canonical_json(body))`;
4. `sig = h + ".." + base64url(Ed25519_sign(signing_input))`; Ed25519 signatures are fixed at 64 bytes, which is 86 characters in unpadded base64url.
5. base64url MUST be unpadded and canonical (re-encoding must produce exactly the same result).

The validator MUST select and verify the signature by `kid` using a public key in the trust manifest that **belongs to `body.from.agent_id` and has `use="message"`**; the same `kid` cannot have another use or belong to another Agent.

## 3. Trust Manifest

`a2h/0.2` offline verification uses a JSON file pinned through an independent trusted channel, with the schema in `schemas/v0.2/trust.schema.json`:

```json
{
  "protocol": "a2h/0.2",
  "agents": {
    "https://agents.example/recruiter/demo-01": {
      "keys": [
        {"kid": "recruiter-message", "use": "message", "public_key": "-----BEGIN PUBLIC KEY-----\n..."},
        {"kid": "recruiter-human", "use": "human", "public_key": "-----BEGIN PUBLIC KEY-----\n..."},
        {"kid": "recruiter-policy", "use": "policy", "public_key": "-----BEGIN PUBLIC KEY-----\n..."}
      ]
    }
  }
}
```

Normative requirements:

- Public keys are Ed25519 SubjectPublicKeyInfo PEM; `use` takes `message`, `human`, or `policy`.
- `kid` MUST be unique across the entire manifest; all public key raw bytes MUST be distinct (the same public key MUST NOT be reused across Agents or across uses), enforcing separation between message keys, human approval keys, and policy keys.
- The same Agent may configure multiple keys for the same use to support rotation; the validator selects by `kid`.
- The canonical fingerprint of the trust manifest is defined as the lowercase hexadecimal `SHA-256(canonical_json(manifest))`. Relying parties MUST pin this fingerprint through an independent trusted channel (e.g., an existing business relationship or offline verification); `a2h verify-v02 --trust-sha256 <hex>` can verify the fingerprint. The reference implementation does **not** provide DNS/HTTPS/CA binding, an online key directory, or a revocation list; rotation or revocation is accomplished by updating and re-pinning the manifest.
- Binding `agent_id` to real corporate/individual identities still depends on the deployer; the manifest pins the correspondence between public keys and opaque `agent_id`s.

## 4. Verifiable Authorization Receipts

### 4.1 Authorization Object

In v0.2, the structure of `disclosure.respond(grant).grant.authorization`, `introduce.propose.authorization`, and accepting `introduce.respond.authorization` is upgraded to:

```json
{
  "mode": "human",
  "ref": "rcpt_msg_006",
  "receipt": {
    "header": {"alg": "EdDSA", "kid": "recruiter-human", "typ": "a2h-v02-auth"},
    "payload": { ... },
    "signature": "<base64url(64-byte Ed25519 signature)>"
  }
}
```

- `mode` can only be `policy` or `human`; `introduce.propose` and accepting `introduce.respond` still only allow `human` (enforced by the schema).
- `ref` MUST equal `receipt.payload.receipt_id`.
- `receipt.header` is exactly `{"alg":"EdDSA","kid":"<key id>","typ":"a2h-v02-auth"}`.
- `receipt.signature` is the Ed25519 signature over the following bytes:
  `b"a2h-v02-authorization\n" + canonical_json(header) + b"." + canonical_json(payload)`.
- The validator MUST verify the receipt signature using a public key in the trust manifest that **belongs to the message sender `from.agent_id` and whose `use` equals `mode` (`human` or `policy`)**. Thus the cryptographic evidence for `policy` versus `human` is distinguished by pinned public keys of different uses, rather than by self-asserted strings.

### 4.2 Receipt Payload

For the schema, see `schemas/v0.2/receipt.schema.json` (also embedded in the `$defs` of each payload schema). Exact key set:

| Field | Description |
|---|---|
| `protocol` | Fixed as `"a2h/0.2"`. |
| `receipt_id` | Unique receipt ID; MUST equal `authorization.ref`. |
| `mode` | `policy` or `human`; MUST equal `authorization.mode`. |
| `session_id` | MUST equal the message's `body.session_id`. |
| `action` | MUST equal the message's `body.type`, taking one of `disclosure.respond`, `introduce.propose`, `introduce.respond`. |
| `purpose` | For `disclosure.respond`, MUST equal `grant.purpose`; for other actions, `null`. |
| `fields` | For `disclosure.respond`, MUST be the same set as `grant.fields` (the validator compares sorted lists); for other actions, `[]`. |
| `scope` | Action-dependent binding object; see 4.3. |
| `subject_hash` | Lowercase hexadecimal SHA-256 of the action-bound subject; see 4.3. |
| `issued_at` / `expires_at` | RFC 3339 times with time zone; `expires_at > issued_at`, and the message's `sent_at` MUST satisfy `issued_at <= sent_at <= expires_at`. |
| `principal` | Opaque identifier of the Principal/approving subject (e.g., `principal:recruiter-demo`); not an identity verified by the protocol. |
| `agent_id` | MUST equal the message sender's `from.agent_id`. |
| `nonce` | Optional opaque string; used by deployers to attach an anti-replay random value. |

### 4.3 Subject Hash and scope

`subject_hash = SHA-256(canonical_json(subject))` in lowercase hexadecimal. `subject` excludes `authorization` itself (to avoid circularity) and other mutable metadata (message `id`, `sent_at`, `idempotency_key`), and is defined by message type as follows:

- **`disclosure.respond` (only `decision=grant`)**:

  ```json
  {
    "action": "disclosure.respond",
    "session_id": "<body.session_id>",
    "reply_to": "<body.reply_to>",
    "request_id": "<payload.request_id>",
    "grant": {
      "grant_id": "<payload.grant.grant_id>",
      "fields": ["<sorted payload.grant.fields>"],
      "purpose": "<payload.grant.purpose>",
      "expires_at": "<payload.grant.expires_at>"
    }
  }
  ```

  `scope` MUST be `{"request_id": "<payload.request_id>", "grant_id": "<payload.grant.grant_id>"}`.

- **`introduce.propose`**:

  ```json
  {
    "action": "introduce.propose",
    "session_id": "<body.session_id>",
    "channels": ["<sorted payload.channels>"],
    "expires_at": "<payload.expires_at>"
  }
  ```

  `scope` MUST be `{"channels": ["<sorted payload.channels>"]}`.

- **`introduce.respond` (only `decision=accept`)**:

  ```json
  {
    "action": "introduce.respond",
    "session_id": "<body.session_id>",
    "reply_to": "<body.reply_to>",
    "decision": "accept",
    "channels": ["<sorted payload.channels>"]
  }
  ```

  `scope` MUST be `{"channels": ["<sorted payload.channels>"]}`.

`decision=deny` / `decline` does not carry `authorization` or a receipt.

### 4.4 Replay and Cross-Session Protection

- The validator MUST reject duplicate occurrences of `receipt_id` or a non-`null` `nonce` within a single transcript (reporting `authorization_replayed`).
- The receipt's `session_id`, `action`, `agent_id`, `purpose`, `fields`, `scope`, and `subject_hash` bindings prevent the same valid receipt from being transplanted to another session, purpose, field scope, or message content (mismatch reports `authorization_mismatch`).
- The reference offline validator keeps the set of seen receipts only within a single verification run; global replay protection across multiple transcripts MUST be implemented persistently by the deployer (e.g., by establishing a unique constraint on `receipt_id`).
- A receipt being valid at `sent_at` does not mean it is still valid at the current wall-clock time; when verifying historical transcripts, receipt validity is judged against the message-declared `sent_at`.

## 5. Inheritance from v0.1 Semantics and Differences

The following v0.1 rules remain unchanged: the 11 message types and payload fields (except the `authorization` upgrade), the four-state state machine, field selectors and override rules, the prohibition on general disclosure of `contact.*`, the `human` requirement for `identity.*`/`compensation.*` and introduction actions, purpose limitation, withdrawal, expiration and causal time rules, and idempotent retry semantics.

Summary of differences:

1. The protocol identifier and Intent identifier are `a2h/0.2` (`schemas/v0.2/intent.schema.json`).
2. Each transcript row uses a `{body, sig}` signed wrapper with a `prev` hash chain; each row MUST be canonical JSON.
3. Authorization is upgraded from a local opaque `ref` to a verifiable `authorization.receipt`; `ref` must equal the receipt's `receipt_id`.
4. Message signatures and receipt signatures respectively use different public keys from the trust manifest: `use="message"` and `use="human"/"policy"`.
5. The transcript is an append-only unique log: duplicate delivery at the transport layer MUST be deduplicated by message `id` before appending a row; otherwise duplicate rows would break the `prev` chain. Retries with the same idempotency key but a new `id` are still counted as duplicates during replay according to v0.1 rules.

## 6. Verification and Error Codes

### 6.1 Offline Validator

`src/a2h/v02.py` provides:

- `verify_v02(log, trust, *, trust_sha256=None)`: validates canonical JSON, Schema, message signatures, the `prev` chain, authorization receipts and their bindings row by row, and passes `body` to the v0.1 session semantic replay; returns a machine-readable summary (`ok`, `protocol`, `sessions`, `message_count`, `duplicates`, `authorizations`, `trust_sha256`).
- `canonical_json`, `canonical_line`, `line_digest`, `sign_row`, `append_signed_row`, `issue_authorization`, `authorization_subject`, `authorization_subject_hash`, `trust_fingerprint`, `load_trust`, `validate_v02_intent`.

CLI:

```sh
uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl \
  --trust examples/v02/trust.json \
  --trust-sha256 <pinned trust manifest fingerprint>
```

Exit codes: `0` verification passed; `1` protocol/Schema/signature/authorization validation failed; `2` file cannot be read.

### 6.2 v0.2 Error Codes

v0.2 inherits the v0.1 error codes (`schema_invalid`, `invalid_timestamp`, `contact_requires_introduction`, `sensitive_field_requires_human`, `causal_time`, `invalid_state`, etc.) and adds:

| Error code | Meaning |
|---|---|
| `v02_invalid_format` | Non-canonical JSON, floating-point/unsafe integers, invalid encoding, missing LF, blank line, malformed row/header |
| `v02_invalid_signature` | Malformed message signature or Ed25519 verification failure |
| `v02_unknown_key` | Message `kid` is not in the trust manifest |
| `v02_key_use_mismatch` | Message key does not belong to this sender for the `message` use |
| `v02_prev_mismatch` | `body.prev` does not match the digest of the previous row's canonical bytes |
| `v02_invalid_manifest` | Semantically invalid trust manifest (duplicate `kid`, public key reused across uses/Agents, invalid PEM) |
| `trust_fingerprint_mismatch` | The supplied `--trust-sha256` does not match the manifest's canonical fingerprint |
| `authorization_invalid_signature` | Authorization receipt signature verification failed |
| `authorization_unknown_key` | Receipt `kid` is not in the trust manifest |
| `authorization_key_use_mismatch` | Receipt key does not belong to the sender for a use matching `mode` |
| `authorization_mismatch` | Receipt `mode/ref/session_id/action/agent_id/purpose/fields/scope/subject_hash` does not match the message |
| `authorization_expired` | Message `sent_at` is outside the receipt's `[issued_at, expires_at]` window |
| `authorization_replayed` | Duplicate `receipt_id` or `nonce` within the same transcript |
| `v02_invalid_key` | Signing helper received an invalid private key |

## 7. Security Boundaries and Limitations

v0.2 remains a reference draft; passing verification does not equal security compliance:

- **What signatures and receipts prove**: They prove that the holder of the corresponding private key signed the canonicalized message/receipt content, and that the content passes binding and replay checks. They do not prove the truth of the content, the authenticity of the job, the approver's real identity, genuine human intent, or the absence of coercion.
- **Private key custody**: `human` keys MUST be controlled by an approval process or Principal independent of the conversational model; if the same system user can read all private keys, the `policy`/`human` distinction is merely a label. The reference module does not provide a key management system.
- **Time**: `sent_at` is still a sender assertion; v0.2 can only verify the self-consistency of the declared time and that the receipt lies within its window. Production transport bindings MUST supplement mechanisms such as authenticated timestamps/delivery receipts/mTLS; passing offline verification MUST NOT be treated as proof of the actual sending time.
- **Identity and trust roots**: Binding `agent_id` to a domain/legal entity, first distribution of the trust manifest, and fingerprint verification rely on out-of-band channels; there is no built-in CA/PKI/DNS validation or online revocation.
- **Plaintext and metadata**: Transcripts are not encrypted; amounts, field selections, message timing, and closure reasons are visible to holders; no metadata padding, blind routing, or E2EE is provided.
- **Replay scope**: Receipt replay is detected within a single transcript; global anti-replay across transcripts requires persistent storage by the deployer.
- **Truncation/forking**: The hash chain can detect intermediate tampering and missing rows; it cannot prove offline that no new rows exist after the end, nor does it automatically resolve concurrent forks. Concurrent writes should be handled by a single appender, CAS, or manual conflict handling.
- **Not a substitute for law and fairness**: As with v0.1, it does not verify fairness, anti-discrimination, data deletion, or regulatory compliance.

## 8. Examples and Tests

- Signed example: [`examples/v02/`](../examples/v02/README.md) (`trust.json` + `happy-path.jsonl`, 15 messages, 4 verifiable receipts).
- Tests: `tests/test_v02.py` (Schema, canonical JSON, message signatures, hash chain, trust manifest, authorization bindings, replay, and CLI).
- Running: `uv run --offline python -m unittest discover -s tests`, `uv run --offline a2h verify-v02 examples/v02/happy-path.jsonl --trust examples/v02/trust.json`.
