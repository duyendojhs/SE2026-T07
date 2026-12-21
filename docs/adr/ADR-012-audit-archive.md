# ADR-012 — Audit archive and checkpoint retention

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** SE2026-T07 — Entropy
- **Related:** ADR-008 (hash chain), ADR-013 (consent/withdrawal); retention implementation #70; anchor implementation #58

## Context

Audit logs are the tamper-evidence backbone of the product. The 1-year retention horizon used for other tables must never silently delete chain history: deleting mid-chain entries destroys verifiability, and deleting the tail after an unverified copy destroys the evidence the archive was meant to preserve.

## Decision

1. **Audit rows are exempt from retention purges.** The retention sweep (#70) never deletes or soft-deletes `audit_logs`. There is no `deleted_at` on audit rows (D-19).
2. **Archive means verified external copy, not a move.** From the 1-year mark, a tenant's chain becomes eligible for archival: export all entries in chain order as canonical JSON Lines (one entry per line) to archive storage outside the DB, together with a manifest (tenant id, entry count, first/last entry hash, checkpoint id + hash, exported-at timestamp, SHA-256 of the export file). DB rows stay in place after archival within this project's horizon.
3. **Archive only after verification.** Export is allowed only when `/audit/verify` returns `valid=true` for the full chain and the external checkpoint anchor matches. A failed verification blocks archival and is itself an incident to investigate, not a reason to purge.
4. **Checkpoint cadence and anchoring stay as implemented (#58, ordered and committed per #181):** checkpoint after the first entry and every 1,000 entries, selected by the highest audit `seq`; every checkpoint is anchored to the per-tenant JSON file under `AUDIT_CHECKPOINT_PATH` only after the database transaction commits (dropped on rollback); verification fails on a missing/unreadable/mismatched anchor.
5. **Restore drill (planned tooling, not yet implemented):** loading an archive JSONL into a scratch database and re-running verification must reproduce `valid=true` before the archive is treated as a backup. Until that tooling exists, archives are evidence copies, not a restore path.
6. **Secret rotation:** rotating `AUDIT_HMAC_SECRET` changes future `actor_hash` values only. Stored hashes remain verifiable because verification recomputes digests from stored fields, never from the secret.

## Consequences

- Storage grows append-only by design; the 1-year mark triggers copying, not deletion.
- Any future proposal to delete audit rows from the DB requires a superseding ADR plus a verified archive and a successful restore drill first.
- Retention job metrics/audit entries (#70) already respect this exemption; no code change is needed beyond this decision record.
- Archive export order is `seq` order (ADR-008). The #181 migration backfills `seq` from the hash-chain topology without changing existing hashes or timestamps, so pre-existing archived or database chains remain verifiable; a damaged chain is still blocked from export because verification fails.
