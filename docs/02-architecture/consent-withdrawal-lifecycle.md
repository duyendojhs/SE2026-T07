# Consent Withdrawal Lifecycle & Purge Completion

**Related:** [`data-model.md`](data-model.md) · [`architecture.md`](architecture.md) · [`../adr/ADR-013-consent-and-ai-flag.md`](../adr/ADR-013-consent-and-ai-flag.md) · [`../adr/ADR-008-audit-hash-chain.md`](../adr/ADR-008-audit-hash-chain.md)

This document defines the durable consent-withdrawal state machine, purge-completion
tracking, legacy reconciliation workflow, concurrency guarantees, and safe
deployment/rollback procedures for `scope_item = "ingestion"` records.

Schema history:
- `c4d5e6f7a8b9` (`consents.purged_at`, parent `a3b4c5d6e7f8`)
- `d5e6f7a8b9c0` (`consents.legacy_unreconciled`, parent `c4d5e6f7a8b9`)

## 1. Consent States & Transitions (`scope_item = "ingestion"`)

| State | `withdrawn_at` | `purged_at` | `legacy_unreconciled` | Authorization (`ensure_member`) | Automated purge eligibility |
|---|---|---|---|---|---|
| Active grant | `NULL` | `NULL` | `FALSE` | `"active"` (profile refresh allowed) | `"regranted"` (skip; never purge or stamp) |
| Unresolved legacy withdrawal | `NOT NULL` | `NULL` | `TRUE` | `"withdrawn"` (block profile refresh) | `"ambiguous_legacy"` (skip; blocks rollout) |
| Ordinary pending withdrawal | `NOT NULL` | `NULL` | `FALSE` | `"withdrawn"` (block profile refresh) | `"withdrawn"` (eligible) |
| Completed withdrawal | `NOT NULL` | `NOT NULL` | `FALSE` | `"withdrawn"` (block profile refresh) | `"already_purged"` (no-op) |

Database CHECK constraints enforce valid combinations on PostgreSQL and SQLModel
metadata:
- `ck_consents_purged_requires_withdrawn`: `purged_at IS NULL OR withdrawn_at IS NOT NULL`
- `ck_consents_legacy_unreconciled_state`: `NOT legacy_unreconciled OR (scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL)`

`_load_ingestion_history` in `backend/app/consents/service.py` enforces both
invariants on every dialect (including SQLite Alembic databases where DDL CHECK
constraints are omitted) by raising `InvalidConsentStateError`.

## 2. Authorization vs. Purge Eligibility

- **Current authorization (`ingestion_authorization_state`):** Returns `"active"`
  when an unwithdrawn grant exists, `"withdrawn"` whenever any withdrawal row
  exists without an active grant (whether pending, completed, or unresolved
  legacy), and `"none"` when no history exists. `ensure_member` blocks profile
  refresh (`login`, `display_name`) for `"withdrawn"` while keeping login
  available for explicit re-grants. Membership is never automatically reactivated.
- **Purge execution eligibility (`ingestion_purge_eligibility`):** Shared across
  the ARQ worker (`purge_member_job`), API inline fallback
  (`withdraw_my_consent`), and daily retention sweep (`run_retention`).
  - Active ingestion grants always prevent delayed or stale purges.
  - Completed withdrawal generations (`purged_at IS NOT NULL`) always return
    `skipped_already_purged` and never delete fresh Pulse submissions or newly
    granted unrelated scopes.
  - Unresolved legacy rows (`legacy_unreconciled = TRUE`) return
    `skipped_ambiguous_legacy` across automated entry points; the retention
    sweep excludes them via partial index `ix_consents_pending_ingestion_purge`
    and logs a zero-PII warning count.
  - Legacy two-argument worker jobs (no `withdrawn_consent_id`) execute only
    when no active grant exists, no unresolved legacy row exists, and exactly
    one ordinary pending withdrawal exists (`skipped_ambiguous` otherwise).
  - Manual `purge_member_personal_data` stamps both `withdrawn_at` and
    `purged_at` on active `ingestion` rows it withdraws (and `purged_at` on
    ordinary pending `ingestion` rows), while setting only `withdrawn_at` on
    non-ingestion scopes (`contribution_map`, `ai_signal`). Unresolved legacy
    rows are never silently stamped by automated or manual broad updates.

## 3. Legacy Classification & Preflight Rollout Gate

Migration `d5e6f7a8b9c0` conservatively flags every pre-existing row matching
`scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL`
as `legacy_unreconciled = TRUE`. Completed rows (`purged_at IS NOT NULL`),
active grants, unrelated scopes, and all post-migration rows remain `FALSE`.
No completion is inferred from timestamps, `Member.active`, sibling rows, audit
ordering, or missing data, and no destructive cleanup runs inside DDL.

- **Schema-compatible inventory (`inventory_ingestion_withdrawals`):** Inspects
  actual `consents` columns using SQLAlchemy Core (`inspect()`) so it runs
  safely across `a3b4c5d6e7f8`, `c4d5e6f7a8b9`, and `d5e6f7a8b9c0`. Output is
  aggregate integer counts only (no member IDs, tenant IDs, logins, display
  names, or resource strings).
- **Preflight gate (`check_legacy_withdrawal_rollout` / `python -m app.consents.preflight --require-migrated`):**
  Exits `2` (blocking `backend/entrypoint.sh` before `uvicorn` starts) when
  required columns are missing, invalid consent states exist, or
  `legacy_unreconciled_rows > 0`. Ordinary runtime multiple pending rows do not
  block backend startup or restart.

## 4. Operator Reconciliation Dispositions

Unresolved historical rows are reconciled explicitly per `consent_id` by a
designated Privacy / Data Protection Operator with database owner sign-off via
`reconcile_legacy_withdrawal` in `backend/app/ingestion/retention.py`. Every
call requires non-empty `operator_id` and `evidence_ref`, acquires the
tenant-scoped member lock, reloads the target row with `populate_existing=True`,
rejects active grants, non-ingestion scopes, wrong tenants, and non-legacy
ordinary pending rows (zero mutation and zero audit on rejection), and records
`consent.purge_reconciled` atomically (with payload hashed into `request_hash`).

| Disposition | Required condition | State change on target row | Audit trail |
|---|---|---|---|
| `mark_purged` | External confirmation that the purge already completed | Preserves `withdrawn_at`; sets `purged_at` and `legacy_unreconciled = FALSE`; leaves active grants, Pulse, non-ingestion scopes, and membership untouched | Appends `consent.purge_reconciled` atomically |
| `execute_purge` | Completion cannot be confirmed and no active ingestion re-grant exists | Runs `execute_member_purge` targeting only `consent_id` (plus ordinary pending rows); untargeted legacy siblings stay untouched | Appends `member.personal_data_purged` + `consent.purge_reconciled` atomically only when `status == "purged"` |
| `confirm_superseded` | External confirmation that no purge occurred because an active ingestion re-grant superseded the withdrawal (verified under lock) | Preserves `withdrawn_at`; keeps `purged_at = NULL`; clears `legacy_unreconciled = FALSE` on target row only; active re-grant, Pulse, non-ingestion scopes, membership, and siblings stay untouched | Appends `consent.purge_reconciled` atomically |

Retry behavior:
- Calling `mark_purged` or `execute_purge` on a row with `purged_at IS NOT NULL`
  returns `skipped_already_purged`.
- Calling `confirm_superseded` again on an already-confirmed superseded row
  (verified by `purged_at IS NULL` and an existing `consent.purge_reconciled`
  audit record for that tenant and consent resource) returns
  `skipped_already_confirmed`.
- Ordinary post-migration pending rows carry no `consent.purge_reconciled` audit
  and are always rejected.

## 5. Concurrency & Transaction Boundaries

- `lock_member(session, tenant_id, member_id)` executes `SELECT ... FOR UPDATE`
  with `populate_existing=True` on `members`, serializing `grant_consent`,
  `withdraw_consent`, `ensure_member`, `reconcile_legacy_withdrawal`, and
  `execute_member_purge` per member under PostgreSQL `READ COMMITTED`.
- All post-lock consent reads use `populate_existing=True` to avoid stale
  identity-map state.
- `execute_member_purge` wraps cleanup, completion stamping, and audit append in
  a single transaction with explicit rollback on failure. The daily retention
  sweep orders candidates deterministically by `(tenant_id, member_id)` and
  passes `commit=False` per member so the sweep commits atomically with its
  `retention.run` audit entries.

## 6. Deployment, Backup, Recovery & Rollback

1. **Quiesce writers and workers:** Stop existing API writers and workers and
   allow in-flight transactions and purge jobs to finish.
2. **Back up and verify recovery:** Take a PostgreSQL backup and preserve any
   external audit anchor files under `AUDIT_CHECKPOINT_PATH`.
3. **Run pre-upgrade inventory:** Execute `python -m app.consents.preflight`
   (zero PII) and archive the JSON counts.
4. **Isolate queued legacy Redis jobs:** Inspect and quarantine pending
   `purge:*` jobs before upgrading.
5. **Apply migrations:** Run `alembic upgrade head` (`-> d5e6f7a8b9c0`) with
   API and worker stopped.
6. **Reconcile unresolved legacy rows:** Resolve each flagged row with
   `reconcile_legacy_withdrawal` until
   `python -m app.consents.preflight --require-migrated` exits `0`.
7. **Activate services:** Start `backend` (entrypoint runs
   `preflight --require-migrated` before `uvicorn`), then start `worker`.
8. **Post-upgrade checks:** Verify `/health`, confirm `preflight` exits `0`,
   run `AuditService.verify` on affected tenants, and alert on any non-zero
   `skipped_ambiguous` or `skipped_ambiguous_legacy` results.

**Rollback:**
- **Preferred (app-only):** Roll back API and worker images while leaving
  `consents.purged_at` and `consents.legacy_unreconciled` intact (drain 3-arg
  `purge:*` jobs before rolling back to a worker lacking 3-arg support).
- **Schema downgrade (last resort):** Online `alembic downgrade` refuses to
  drop `legacy_unreconciled` while any row is `TRUE` or `purged_at` while any
  row is `NOT NULL`, unless `ALLOW_LOSSY_CONSENT_DOWNGRADE=1` is set after
  exporting `(consent_id, tenant_id, member_id, consent_version, withdrawn_at, purged_at, legacy_unreconciled)`
  to encrypted backup storage. Offline `--sql` downgrade bypasses online count
  guards.
