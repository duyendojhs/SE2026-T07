# Consent Withdrawal Lifecycle & Purge Completion (#177)

This document describes the durable purge-completion model introduced by
Alembic revision `c4d5e6f7a8b9` (`consents.purged_at`, parent `a3b4c5d6e7f8`)
in PR #180.

## State Machine (`scope_item = "ingestion"`)

| State | `withdrawn_at` | `purged_at` | Authorization (`ensure_member`) | Purge eligibility (worker / inline / sweep) |
|---|---|---|---|---|
| `ACTIVE_GRANT` | `NULL` | `NULL` | `"active"` (refresh allowed) | `"regranted"` (skip; never purge/stamp) |
| `WITHDRAWN_PENDING_PURGE` | `NOT NULL` | `NULL` | `"withdrawn"` (block refresh) | `"withdrawn"` (eligible if not ambiguous legacy) |
| `WITHDRAWN_PURGED` | `NOT NULL` | `NOT NULL` | `"withdrawn"` (block refresh) | `"already_purged"` (no-op) |
| Invalid (forbidden) | `NULL` | `NOT NULL` | Raises `InvalidConsentStateError` | Raises `InvalidConsentStateError` |

The invalid state is enforced at the database layer on PostgreSQL (and via
`SQLModel.metadata.create_all` in SQLite tests) by
`CHECK ck_consents_purged_requires_withdrawn`, and in
`backend/app/consents/service.py` (`_load_ingestion_history`). Note: Alembic
`c4d5e6f7a8b9` skips the DDL CHECK on SQLite; the service-layer guard still
fails closed on every dialect.

## Shared Rules Across All Automated Entry Points

- **Separate authorization vs. purge eligibility:** `ingestion_authorization_state`
  keeps profile refresh blocked across both `WITHDRAWN_PENDING_PURGE` and
  `WITHDRAWN_PURGED` (F03). `ingestion_purge_eligibility` enforces the exact
  same checks for **worker (`purge_member_job`), inline fallback
  (`withdraw_my_consent`), and daily retention sweep (`run_retention`)** —
  preventing delayed/stale revokes (F04), cycle-2 missed sweeps (F05),
  completed-job replays (F06), and unsafe replays of ambiguous pre-migration
  withdrawals (F07).
- **Partial index:** `ix_consents_pending_ingestion_purge` indexes
  `(tenant_id, member_id)` where
  `scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL`.
  The daily sweep queries this predicate directly instead of filtering
  `Member.active == True`.
- **Atomicity:** `execute_member_purge` runs under `lock_member`
  (`SELECT ... FOR UPDATE` with `populate_existing=True`), reloads consent
  history with `populate_existing=True`, deletes Pulse rows, anonymizes logins,
  stamps `purged_at` on covered `ingestion` rows, appends one
  `member.personal_data_purged` audit record (with `purged_consent_ids` UUIDs
  included in the hashed `request_payload` / `request_hash`, not stored
  plaintext, and no PII), and commits atomically (or flushes inside
  `run_retention`). Any failure rolls back the full unit of work.
- **Manual purge:** `purge_member_personal_data` stamps both `withdrawn_at` and
  `purged_at` on any active `ingestion` row it withdraws (and `purged_at` on any
  pending `ingestion` row), while setting only `withdrawn_at` on unrelated scopes
  (`contribution_map`, `ai_signal`).
- **Legacy 2-argument worker jobs:** When `withdrawn_consent_id` is omitted,
  jobs execute only if there is exactly one pending withdrawal, no active
  grant, and no ambiguous legacy history; multiple pending rows return
  `skipped_ambiguous`.

## Legacy Data Safety & Reconciliation

The migration is **schema-only** (`purged_at` is nullable with no default).
Pre-existing `withdrawn_at IS NOT NULL` rows are never auto-marked purged and
never auto-purged inside Alembic.

- **Schema-compatible inventory (F09):** `inventory_ingestion_withdrawals(session)`
  uses SQLAlchemy Core inspection (`inspect(session.connection()).get_columns("consents")`)
  so it runs safely at **both** parent revision `a3b4c5d6e7f8` (before
  `purged_at` exists) and head `c4d5e6f7a8b9`. It outputs aggregate integer
  counts only (zero PII).
- **Preflight rollout gate:** `check_legacy_withdrawal_rollout(session)` and
  `python -m app.consents.preflight --require-migrated` exit `2` (blocking
  activation in `backend/entrypoint.sh`) when any of the following exist:
  - `invalid_purged_without_withdrawn > 0`
  - `ambiguous_inactive_or_unverified > 0`
  - `multiple_pending_rows_members > 0`
  - missing `consents.purged_at` column (when `--require-migrated` is set)
- **Never infer completion automatically** from timestamps, `Member.active`,
  absence of Pulse/personal metadata, or audit ordering.
- **Explicit reconciliation (owner: designated Privacy / Data Protection
  Operator with DB owner sign-off):** Call `reconcile_legacy_withdrawal(...)`
  per ambiguous consent row with a required `evidence_ref` and `operator_id`:
  - `disposition="mark_purged"`: only with external confirmation that the purge
    already completed; stamps `purged_at` and appends `consent.purge_reconciled`
    audit atomically.
  - `disposition="execute_purge"`: when completion cannot be confirmed and no
    active ingestion re-grant exists; executes `execute_member_purge` targeting
    that `consent_id` and records `member.personal_data_purged` atomically.
- **Unreconciled new withdrawals (F08):** While an inactive member's legacy
  withdrawal row remains unreconciled (`purged_at IS NULL` with no completed
  generation), automated entry points return `skipped_ambiguous_legacy` to
  prevent unsafe F07 replays. Once the operator reconciles the prior row, the
  new withdrawal executes **exactly once** via worker, inline fallback, or
  retention sweep. Alert on any non-zero `skipped_ambiguous_legacy` count.

## Safe Deployment Ordering

1. **Quiesce all writers and workers:** Stop old `backend` API (or enter
   maintenance/read-only mode) and old `worker`; allow in-flight transactions
   and purge jobs to finish.
2. **Backup and verify recovery:** Snapshot PostgreSQL (plus any external
   audit anchor files under `AUDIT_CHECKPOINT_PATH`) and confirm restore path.
3. **Run pre-upgrade inventory & preflight at `a3b4c5d6e7f8`:** Run
   `python -m app.consents.preflight` and archive the zero-PII JSON report.
4. **Isolate queued legacy Redis jobs:** Inspect/quarantine queued `purge:*`
   jobs and cron runs. Do not let un-reconciled legacy 2-arg jobs fire blindly
   against un-reconciled history; record affected obligations for reconciliation.
5. **Apply schema-only migration:** Run `alembic upgrade head`
   (`a3b4c5d6e7f8` -> `c4d5e6f7a8b9`) with API and worker stopped.
6. **Reconcile ambiguous legacy rows (if blocked):** Run
   `reconcile_legacy_withdrawal(...)` until
   `python -m app.consents.preflight --require-migrated` exits `0`.
7. **Activate new API, then new worker:** Start `backend` (entrypoint re-runs
   `preflight --require-migrated`) and then `worker`.
8. **Post-upgrade verification:** Confirm `preflight --require-migrated` exits
   `0`, verify `AuditService.verify` on affected tenants, and alert on any
   non-zero `skipped_ambiguous` / `skipped_ambiguous_legacy` worker or inline
   response status (the daily retention sweep logs a warning with the aggregate
   `skipped_ambiguous_legacy` count, without PII).

## Rollback

- **Preferred (app-only):** Stop new worker, drain/quarantine any queued 3-arg
  `purge:*` jobs (required before rolling back to any pre-`3a58936` worker),
  and roll back API/worker images while leaving `consents.purged_at`,
  `ck_consents_purged_requires_withdrawn`, and
  `ix_consents_pending_ingestion_purge` intact.
- **Schema downgrade (last resort):** `alembic downgrade a3b4c5d6e7f8` refuses
  to run when any row has `purged_at IS NOT NULL` unless
  `ALLOW_LOSSY_CONSENT_DOWNGRADE=1` is set explicitly after exporting the
  `(consent_id, tenant_id, member_id, consent_version, withdrawn_at, purged_at)`
  mapping to encrypted backup storage. Note: offline `--sql` downgrade bypasses
  this online count guard.

## Scope Boundary (PR 2)

`consents.purged_at` tracks purge completion of each consent withdrawal
generation. It does **not** prevent GitHub backfill (F01) or webhook intake
(F02) from re-ingesting logins after withdrawal, nor does it remediate
historical `RawEvent` rows. Those belong to PR 2 (tenant-scoped HMAC withdrawal
markers).
