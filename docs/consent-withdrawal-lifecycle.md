# Consent Withdrawal Lifecycle & Purge Completion (#177)

This document describes the durable purge-completion and legacy-reconciliation
model introduced by Alembic revisions:

- `c4d5e6f7a8b9` (`consents.purged_at`, parent `a3b4c5d6e7f8`)
- `d5e6f7a8b9c0` (`consents.legacy_unreconciled`, parent `c4d5e6f7a8b9`)

## State Machine (`scope_item = "ingestion"`)

| State | `withdrawn_at` | `purged_at` | `legacy_unreconciled` | Auth (`ensure_member`) | Automated purge |
|---|---|---|---|---|---|
| `ACTIVE_GRANT` | `NULL` | `NULL` | `FALSE` | `"active"` (refresh allowed) | `"regranted"` (skip) |
| `UNRESOLVED_LEGACY` | `NOT NULL` | `NULL` | `TRUE` | `"withdrawn"` (block refresh) | `"ambiguous_legacy"` (skip; blocks rollout) |
| `ORDINARY_PENDING` | `NOT NULL` | `NULL` | `FALSE` | `"withdrawn"` (block refresh) | `"withdrawn"` (eligible) |
| `COMPLETED` | `NOT NULL` | `NOT NULL` | `FALSE` | `"withdrawn"` (block refresh) | `"already_purged"` (no-op) |

Invalid combinations (including `purged_at IS NOT NULL` with `withdrawn_at IS NULL`,
or `legacy_unreconciled = TRUE` on non-ingestion / active / completed rows) are
rejected by CHECK constraints (`ck_consents_purged_requires_withdrawn`,
`ck_consents_legacy_unreconciled_state`) on PostgreSQL and SQLModel metadata,
and fail closed with `InvalidConsentStateError` in `_load_ingestion_history`.

## Key Guarantees (F03–F12)

- **F03 (Auth refresh):** `ingestion_authorization_state` blocks profile refresh
  for pending, completed, and unresolved legacy withdrawals until an explicit
  new active grant exists.
- **F04–F06 (Generation lifecycle):** Delayed/stale jobs never revoke active
  re-grants; inactive cycle-2 withdrawals are swept via partial index
  `ix_consents_pending_ingestion_purge` (`... AND NOT legacy_unreconciled`);
  completed generations return `skipped_already_purged` on replay.
- **F07–F08 (Legacy replay safety & fresh obligations):** `legacy_unreconciled`
  keeps unresolved pre-migration rows out of automated purges, inline fallback,
  worker (2-arg & 3-arg), and sweep (which emits a zero-PII warning log).
  Ordinary post-migration withdrawals (`legacy_unreconciled = FALSE`) are never
  blocked by or stamped onto unresolved legacy siblings.
- **F09 (Schema-compatible inventory):** `inventory_ingestion_withdrawals` uses
  SQLAlchemy Core `inspect()` and runs safely across `a3b4c5d6e7f8`,
  `c4d5e6f7a8b9`, and `d5e6f7a8b9c0` (integer counts only, zero PII, never
  reads `members.login` or `members.display_name`).
- **F10 (Per-row reconciliation isolation):** Reconciling one unresolved legacy
  row (`C1`) sets `C1.purged_at` and `C1.legacy_unreconciled = FALSE` only;
  sibling `C2` stays `legacy_unreconciled = TRUE` and rollout stays blocked
  until `C2` is reconciled independently. Broad `pending_ingestion` updates
  filter `legacy_unreconciled = FALSE` (with an explicit targeted carve-out only
  for operator `execute_purge`).
- **F11 (Reconciliation with active re-grant):** Evidence-backed
  `reconcile_legacy_withdrawal(..., disposition="mark_purged")` is permitted
  even while an active ingestion grant exists, leaving the active grant, Pulse,
  scope `b`/`c`, and `Member` state untouched. `disposition="execute_purge"`
  remains blocked (`skipped_regranted`) while re-granted. Both dispositions
  require `operator_id` + `evidence_ref` and record `consent.purge_reconciled`
  atomically inside `lock_member`.
- **F12 (Startup restart resilience):** `check_legacy_withdrawal_rollout` /
  `python -m app.consents.preflight --require-migrated` blocks startup **only**
  on missing columns, invalid consent states, or `legacy_unreconciled_rows > 0` —
  never on ordinary runtime `multiple_pending_rows_members`.

## Deployment & Rollback

1. Quiesce old API writers and workers; let in-flight jobs finish.
2. Back up PostgreSQL and audit anchor files under `AUDIT_CHECKPOINT_PATH`.
3. Run `python -m app.consents.preflight` at the existing revision (zero PII).
4. Isolate queued legacy Redis `purge:*` jobs.
5. Run `alembic upgrade head` (`-> d5e6f7a8b9c0`). Every pre-existing withdrawn
   uncompleted ingestion row is conservatively marked `legacy_unreconciled = TRUE`;
   all new rows default to `FALSE`.
6. Reconcile any `legacy_unreconciled = TRUE` rows explicitly via
   `reconcile_legacy_withdrawal` until
   `python -m app.consents.preflight --require-migrated` exits `0`.
7. Start new `backend` API (entrypoint runs `preflight --require-migrated`),
   then new `worker`.
8. **Rollback:** Preferred rollback is app-only (draining 3-arg `purge:*` jobs
   before rolling back to any pre-`3a58936` worker) while keeping both
   `purged_at` and `legacy_unreconciled` columns in place. Online
   `alembic downgrade` refuses to drop `legacy_unreconciled` while any row is
   `TRUE` or `purged_at` while any row is `NOT NULL`, unless
   `ALLOW_LOSSY_CONSENT_DOWNGRADE=1` is set after encrypted backup/export.
   Offline `--sql` downgrade bypasses the live count guard.

## Scope Boundary (PR 2)

Backfill identity filtering (F01), webhook identity filtering and `RawEvent`
remediation (F02), and tenant-scoped HMAC withdrawal markers remain deferred
to PR 2.
