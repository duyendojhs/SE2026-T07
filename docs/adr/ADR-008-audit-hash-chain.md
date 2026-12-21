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
- Each tenant's chain has a monotonic `seq` (`BIGINT NOT NULL`, `UNIQUE (tenant_id, seq)`, 1..N) assigned at append time. Append tip lookup, checkpoint tip, verification, and the audit read API order by `seq` — never by `(created_at, id)`, because equal microsecond timestamps with random UUIDv4 values are not monotonic.
- PostgreSQL serializes same-tenant appends with a transaction-scoped `pg_advisory_xact_lock` keyed on the tenant before reading the tip; different tenants do not block each other. The insert runs in a savepoint with bounded retries on `IntegrityError`, so a conflict never rolls back unrelated caller work already in the transaction.
- Create `audit_checkpoints` after the first entry (`seq = 1`) and every 1,000 entries (`seq % 1000 = 0`), always pointing at the entry with the highest `seq`. Verification checks the checkpoint, then walks the existing chain; it asserts that the checkpoint entry belongs to the tenant, selects the checkpoint with the highest pointed `seq` (missing entry ranked highest so it is reported), and checks both `prev_hash` links and contiguous `seq` values.
- External checkpoint anchors are written only after the caller commits (`Session.after_commit`), using unique temporary filenames and atomic replace; a rollback drops any pending anchor. This avoids orphan anchor files leading the database.
- Missing checkpoint, or a checkpoint pointing at a gone entry, yields `valid: false` or `unknown` — never an automatic `true`.

## Existing-data recovery (#181)

- Migration `a5b6c7d8e9f0_audit_chain_seq` adds `seq` and backfills it per tenant by walking `GENESIS -> prev_hash -> entry_hash`. Historical `entry_hash`, `prev_hash`, and `created_at` values are never modified, and `UNIQUE (tenant_id, prev_hash)` stays in place.
- Tenants previously wedged by inverted `(created_at, id)` ties become appendable again as soon as the migration backfills their chain. Chains damaged by tampering still get deterministic `seq` values during the fallback, but `verify()` continues to report the break instead of hiding it.
- Rollback is a normal downgrade that drops the unique constraint and `seq` column; it does not alter chain bytes.

## Consequences

- Entry tampering/deletion and broken checkpoints are detectable.
- Write cost rises: acquire a per-tenant lock, read the last entry by `seq`, write periodic checkpoints.
- Later archival must preserve checkpoints and never delete mid-chain entries; this is the prerequisite for ADR-012 in S5.
