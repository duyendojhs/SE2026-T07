# ADR-008 — Append-only audit via hash chain

- **Status:** Accepted
- **Date:** 2026-10-25
- **Deciders:** SE2026-T07 — Entropy

## Context

Audit must prove each workspace's action chain, store no login/email, and forbid edits or deletions inside the chain. The chain must stay verifiable after checkpointing/archival.

## Decision

- One chain per tenant; the first entry uses `prev_hash = GENESIS` (`0` x 64).
- `entry_hash = SHA256(prev_hash || timestamp || tenant_id || actor_hash || action || resource || request_hash)`.
- Store only `actor_hash = HMAC(secret, actor_id)`; never login/email.
- `request_hash` is the SHA-256 of the canonical payload; the raw payload is never stored.
- `audit_logs` has no `deleted_at` and blocks update/delete at the ORM layer.
- Create `audit_checkpoints` after the first entry and every 1,000 entries. Verification checks the checkpoint, then walks the existing chain.
- Missing checkpoint, or a checkpoint pointing at a gone entry, yields `valid: false` or `unknown` — never an automatic `true`.

## Consequences

- Entry tampering/deletion and broken checkpoints are detectable.
- Write cost rises: read the last entry, write periodic checkpoints.
- Later archival must preserve checkpoints and never delete mid-chain entries; this is the prerequisite for ADR-012 in S5.
