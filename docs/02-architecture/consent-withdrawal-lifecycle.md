# Consent Withdrawal Lifecycle & Purge Completion

**Related:** [`data-model.md`](data-model.md) · [`architecture.md`](architecture.md) · [`../adr/ADR-013-consent-and-ai-flag.md`](../adr/ADR-013-consent-and-ai-flag.md) · [`../adr/ADR-008-audit-hash-chain.md`](../adr/ADR-008-audit-hash-chain.md)

This document defines the durable consent-withdrawal state machine, purge-completion
tracking, legacy reconciliation workflow, concurrency guarantees, and safe
deployment/rollback procedures for `scope_item = "ingestion"` records.

Schema history:
- `c4d5e6f7a8b9` (`consents.purged_at`, parent `a3b4c5d6e7f8`)
- `d5e6f7a8b9c0` (`consents.legacy_unreconciled`, parent `c4d5e6f7a8b9`)
- `e6f7a8b9c0d1` (merge consent lifecycle and audit chain heads)
- `f7a8b9c0d1e2` (`withdrawal_login_markers`, parent `e6f7a8b9c0d1`)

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
- **Preflight gate (`check_legacy_withdrawal_rollout` / `python -m app.consents.preflight --require-migrated --require-marker-key`):**
  Exits `2` (blocking `backend/entrypoint.sh` before `uvicorn` starts) when
  required columns/tables are missing, invalid consent states exist,
  `legacy_unreconciled_rows > 0`, or the dedicated withdrawal marker HMAC key
  ring is missing/invalid/mismatched (even when `withdrawal_login_markers` is
  empty). `WorkerSettings.on_startup` runs the same
  `verify_runtime_marker_key_readiness` check before processing jobs.
  Ordinary runtime multiple pending rows do not block backend startup or
  restart.

### Shared HMAC Key Provisioning & Rotation (Backend + Worker)

- Provision the same `WITHDRAWAL_MARKER_HMAC_SECRET`,
  `WITHDRAWAL_MARKER_KEY_ID`, and `WITHDRAWAL_MARKER_PREVIOUS_SECRETS` to both
  `backend` and `worker` from the same secret manager/environment source (see
  `.env.example`, `compose.yml`, and `compose.coolify.yml`).
- Never reuse `AUDIT_HMAC_SECRET` or `SESSION_SECRET`; validation rejects
  reused values with static secret-free diagnostic codes.
- Verify backend and worker parity by comparing the non-secret
  `active_key_fingerprint` emitted in preflight JSON and worker startup logs
  (never log raw secrets).
- During rotation, move the prior secret under its existing `key_id` into
  `WITHDRAWAL_MARKER_PREVIOUS_SECRETS`, set a new `key_id` and secret as
  active, restart both services, and retain every `key_id` referenced by active
  marker rows. Never overwrite an existing active or retired `key_id` with
  different secret bytes.
- Recording a member's consent withdrawal remains committed even if an inline
  purge cannot execute due to marker key unavailability; the response reports
  `purge: "pending_unavailable"` instead of falsely claiming `"completed"`.

### Automatic Pending Purge Recovery & Deadline Monitoring

- `WorkerSettings` registers `run_pending_purge_recovery_sweep` as a unique
  periodic ARQ cron job (`minute={0, 15, 30, 45}`, `unique=True`) in addition
  to the daily `run_retention_job` backstop (`03:17` UTC).
- Each sweep excludes superseded obligations (rows sharing the same
  `(tenant_id, member_id, scope_item, consent_version)` with an active
  `withdrawn_at IS NULL` grant) in SQL via `NOT EXISTS` **before** applying
  `COUNT(*)` and `LIMIT PURGE_RECOVERY_BATCH_SIZE` (`50`), while keeping the
  transactional lock-level re-check inside `recover_pending_member_purge`.
- Each sweep advances a per-engine keyset cursor `(withdrawn_at, id)` (with
  wrap-around at the tail) so cooldown-bound, already-queued, in-progress, or
  repeatedly failing actionable rows cannot starve newer eligible obligations
  across consecutive sweeps. (Cross-replica durable scheduling under large
  numbers of permanently blocked actionable rows would require a separate
  schema change.)
- Terminal failed Redis jobs are replaced atomically via Lua CAS only when the
  exact failed bytes and `(tenant_id, member_id, consent_id)` target match,
  the marker key ring is valid, and the failure age exceeds
  `PURGE_RECOVERY_RETRY_COOLDOWN_SECONDS` (`300` seconds) to prevent retry
  storms. Active re-grants always skip recovery (`skipped_regranted`).
- When Redis is unavailable, recovery falls back to bounded inline
  `execute_member_purge`. When the marker key ring is unavailable, the sweep
  pauses enqueues and inline execution while leaving withdrawals committed.
- Aggregate zero-PII deadline counts cover all actionable (non-superseded)
  ordinary pending obligations even beyond `batch_size`, emitting `WARNING` at
  18 hours (`approaching_deadline`) and `ERROR` at 24 hours (`overdue`).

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
- Global lock order across cooperating purge, retention, and consent paths:
  1. `Tenant` rows (`FOR NO KEY UPDATE`, ascending `tenant_id`).
  2. `Member` rows (`FOR UPDATE`, ascending `(tenant_id, member_id)`).
  3. Withdrawal marker key registry advisory lock (2-argument
     `pg_advisory_xact_lock`, disjoint from `AuditService`'s 1-argument
     per-tenant advisory lock) before verifying `key_fingerprint` compatibility
     and writing `withdrawal_login_markers`, preventing cross-tenant
     first-write races that could split a single `key_id` across incompatible
     secrets.
  4. Retention/purge DML (deterministic `id ASC` per table).
  5. Per-tenant audit advisory locks (ascending `tenant_id`).
- All post-lock consent reads use `populate_existing=True` to avoid stale
  identity-map state.
- `execute_member_purge` wraps cleanup, marker persistence, completion stamping,
  and audit append in a single transaction with explicit rollback on failure.
  The daily retention sweep orders candidates deterministically by
  `(tenant_id, member_id)` and passes `commit=False` per member so the sweep
  commits atomically with its `retention.run` audit entries.

## 6. Deployment, Backup, Recovery & Rollback

1. **Quiesce writers and workers:** Stop existing API writers and workers and
   allow in-flight transactions and purge jobs to finish.
2. **Back up and verify recovery:** Take a PostgreSQL backup and preserve any
   external audit anchor files under `AUDIT_CHECKPOINT_PATH`.
3. **Run pre-upgrade inventory:** Execute `python -m app.consents.preflight`
   (zero PII) and archive the JSON counts.
4. **Isolate queued legacy Redis jobs:** Inspect and quarantine pending
   `purge:*` jobs before upgrading.
5. **Apply migrations:** Run `alembic upgrade head` (`-> f7a8b9c0d1e2`) with
   API and worker stopped.
6. **Reconcile unresolved legacy rows:** Resolve each flagged row with
   `reconcile_legacy_withdrawal` until
   `python -m app.consents.preflight --require-migrated --require-marker-key` exits `0`.
7. **Activate services:** Start `backend` (entrypoint runs
   `preflight --require-migrated --require-marker-key` before `uvicorn`), then
   start `worker` (`WorkerSettings.on_startup` validates the same key ring and
   logs the non-secret `active_key_fingerprint`).
8. **Post-upgrade checks:** Verify `/health`, confirm `preflight` exits `0`,
   confirm backend and worker report identical non-secret
   `active_key_fingerprint` values, run `AuditService.verify` on affected
   tenants, and alert on any non-zero `skipped_ambiguous`,
   `skipped_ambiguous_legacy`, or `pending_unavailable` results.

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
