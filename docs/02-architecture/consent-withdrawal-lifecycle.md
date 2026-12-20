# Consent Withdrawal Lifecycle & Purge Completion

**Related:** [`data-model.md`](data-model.md) · [`architecture.md`](architecture.md) · [`../adr/ADR-013-consent-and-ai-flag.md`](../adr/ADR-013-consent-and-ai-flag.md) · [`../adr/ADR-008-audit-hash-chain.md`](../adr/ADR-008-audit-hash-chain.md)

This document defines the durable consent-withdrawal state machine, purge-completion
tracking, legacy reconciliation workflow, concurrency guarantees, and safe
deployment/rollback procedures for `scope_item = "ingestion"` records.

Schema history:
- `c4d5e6f7a8b9` (`consents.purged_at`, parent `a3b4c5d6e7f8`)
- `d5e6f7a8b9c0` (`consents.legacy_unreconciled`, parent `c4d5e6f7a8b9`)
- `e6f7a8b9c0d1` (`withdrawal_login_markers`, parent `d5e6f7a8b9c0`)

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
  required columns or `withdrawal_login_markers` are missing, invalid consent
  states exist, `legacy_unreconciled_rows > 0`, or marker key-ring validation /
  active row `key_fingerprint` checks fail (`withdrawal_markers.status == "blocked"`).
  Ordinary runtime multiple pending rows do not block backend startup or restart.
  **Operational caveat:** when `WITHDRAWAL_MARKER_HMAC_SECRET` is unset (or empty)
  and **zero** active rows exist in `withdrawal_login_markers`, preflight exits `0`
  so fresh local environments can boot; the first withdrawal purge will then fail
  closed with HTTP `503` until the secret is configured. Without
  `--require-migrated`, a missing `withdrawal_login_markers` table is skipped.
  The `worker` container does not execute preflight independently and relies on
  `depends_on: backend: condition: service_healthy`.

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
- `execute_member_purge` fails fast by validating the active withdrawal marker
  key ring and checking global `key_fingerprint` compatibility for `key_id`
  **before** mutating `RawEvent`, `PulseResponse`, activity tables, or
  `Consent`. It persists `WithdrawalLoginMarker` rows strictly **before**
  replacing `member.login` with `withdrawn-<12hex>`, then wraps cleanup,
  completion stamping, and audit append in a single transaction with explicit
  rollback on failure. The daily retention sweep orders candidates
  deterministically by `(tenant_id, member_id)` and passes `commit=False` per
  member so the sweep commits (or rolls back on `WithdrawalMarkerKeyError`)
  atomically across all discovered tenants with its `retention.run` audit entries.

## 6. Withdrawal Login Markers, Key Configuration & Safe Rotation

To keep login-only payloads suppressed after a purged member's raw `login` is
replaced with `withdrawn-<12hex>` without retaining raw logins, emails, display
names, or additional numeric GitHub IDs, `execute_member_purge` stores rows in
`withdrawal_login_markers`:

- **Pseudonymous data classification:** Markers are **pseudonymous personal data
  (not anonymous)**. Each row stores a length-prefixed, domain-separated
  HMAC-SHA256 digest (`withdrawal-login-marker:v1`) of `(tenant_id, strip().lower(member.login))`,
  plus `key_id`, non-secret domain-separated `key_fingerprint`
  (`withdrawal-marker-key-fp:v1`), nullable `(source_consent_id, source_consent_scope)`,
  `created_at`, and nullable `retired_at`.
- **Relational invariants:** Composite foreign keys bind `(tenant_id, member_id)`
  to `members(tenant_id, id)` and `(tenant_id, source_consent_id, member_id, source_consent_scope)`
  to `consents(tenant_id, id, member_id, scope_item)`. Check constraint
  `ck_wlm_source_consent_tuple` permits either both columns `NULL` (manual purge
  without a withdrawal consent row) or both non-`NULL` with
  `source_consent_scope = 'ingestion'`, preventing partial-NULL skips under
  PostgreSQL `MATCH SIMPLE`. Format checks enforce `key_id` (`^[A-Za-z0-9._-]{1,32}$`)
  and lowercase 64-character hex for `login_hmac` and `key_fingerprint` on both
  PostgreSQL (regex) and SQLite (`GLOB`).
- **Environment variables (shared identically across `backend` and `worker`):**
  - `WITHDRAWAL_MARKER_HMAC_SECRET`: dedicated secret (minimum 16 bytes;
    recommended 32 random bytes, e.g., `openssl rand -hex 32`), no leading or
    trailing whitespace. Never reuse `AUDIT_HMAC_SECRET` or `SESSION_SECRET`.
    Runtime defaults to `None` (no insecure default).
  - `WITHDRAWAL_MARKER_KEY_ID`: active key identifier matching
    `^[A-Za-z0-9._-]{1,32}$` (default `"v1"`).
  - `WITHDRAWAL_MARKER_PREVIOUS_SECRETS`: optional JSON object mapping retained
    historical `key_id` strings to their secrets (e.g., `{"v1":"<old-secret>"}`).
    Malformed JSON, non-object/non-string entries, short/padded secrets, and
    duplicate `key_id` values are rejected on write and invalidate shadowed keys
    on read.
- **Immutability & safe rotation:** **Never overwrite secret bytes under an
  existing `key_id`.** On write, `verify_marker_key_fingerprint_compatibility`
  rejects any secret whose `key_fingerprint` differs from existing rows for that
  `key_id`. On read, mismatched or missing keys mark the purged member's markers
  unverifiable and fail closed. To rotate from `v1` to `v2`:
  1. Generate a new dedicated secret for `v2`.
  2. Set `WITHDRAWAL_MARKER_KEY_ID=v2`, `WITHDRAWAL_MARKER_HMAC_SECRET=<v2-secret>`,
     and `WITHDRAWAL_MARKER_PREVIOUS_SECRETS={"v1":"<v1-secret>"}` identically on
     both `backend` and `worker`.
  3. Run `python -m app.consents.preflight --require-migrated` and verify exit `0`.
  4. Keep every old `key_id` in `WITHDRAWAL_MARKER_PREVIOUS_SECRETS` while any
     active (`retired_at IS NULL`) marker row references it.
- **Historical, rename & reuse limitations:**
  - Pre-migration purged rows lack markers; when a purged member lacks a
    verifiable active marker, the tenant filter fails closed on unresolved
    login-only actors while preserving trusted positive integer `id` actors and
    aggregates.
  - Re-purging a member whose `login` is already `withdrawn-<12hex>` cannot mint
    a new key-version marker from the placeholder, so prior keys must remain
    configured until markers are explicitly retired.
  - Only `member.login` at purge time is HMAC-marked (not prior unrecorded
    aliases or `display_name`). Unsupported free-text Git `name`/`email` fields
    inside `pusher`, `commit`, `head_commit`, and `commits[]` are minimized on
    intake (`strip_payload`) and during redaction (`redact_payload_for_withdrawal`).
    Trusted positive integer GitHub `id` values always take precedence to
    separate renamed accounts and reused logins; login-only payloads reusing a
    withdrawn login remain suppressed while its marker is active.
- **Zero-secret logging:** Validation errors and preflight JSON report only
  `key_id` values and non-secret error codes—never key bytes, raw secrets, or
  raw `previous_secrets` JSON.

## 7. HTTP 503 Contract, ARQ Recovery & 24-Hour Monitoring

- **HTTP withdrawal contract (`POST /api/v1/tenants/{slug}/me/consents/{scope}/withdraw`):**
  Withdrawal intent (`withdrawn_at`) and `consent.withdrawn` audit commit
  **before** purge scheduling. Dashboard cache invalidation runs in a `finally`
  block regardless of purge outcome.
  - When a purge job is newly enqueued, already queued/deferred, or already in
    progress, returns HTTP `200` with `purge: "scheduled"`.
  - When inline purge fallback runs and succeeds, returns HTTP `200` with
    `purge: "completed"` (or `"already_purged"` / `"skipped_regranted"`).
  - When `WithdrawalMarkerKeyError` occurs on inline fallback, when ARQ holds a
    terminal failed result (`terminal_failed`), or when ARQ holds a completed
    result (`terminal_complete`) while the DB row remains an ordinary pending
    obligation, returns **HTTP `503 Service Unavailable`** with `granted: false`,
    `withdrawn_at`, `purge: "pending_unavailable"`, `retryable: true`, and a
    zero-secret `detail`.
  - Repeating `withdraw` while `changed: false` preserves the original
    `withdrawn_at`, emits **no** duplicate `consent.withdrawn` audit, and
    retries scheduling/executing any ordinary pending obligation (returning
    `"already_purged"` once completed or `"skipped_ambiguous_legacy"` for
    unresolved legacy rows).
- **ARQ deterministic job & recovery semantics:**
  - Job ID is deterministic per withdrawal generation:
    `purge:{tenant_id}:{member_id}:{withdrawn_consent_id}`.
  - `purge_member_job` catches `WithdrawalMarkerKeyError`, logs a static
    zero-secret message, and raises `Retry(defer=60)`. Under ARQ's default
    `max_tries=5`, repeated failure stores a terminal failed result
    (`success=False`, TTL `3600s`). Do **not** enable `keep_result_forever=True`
    (incompatible with ARQ `0.28.0` failed-result expiry handling).
  - `enqueue_member_purge_status` inspects `result`, `in-progress`, `queue`, and
    `job` keys atomically. When `allow_failed_recovery=True` (active marker key
    ring valid) and the stored result is a verified failed `purge_member_job`
    payload, an atomic Redis Lua compare-and-set script deletes the exact
    matched failed result and retry counter, writes a fresh job payload, and
    adds it back to `arq:queue`—refusing if any active `job`, `in-progress`, or
    `queue` entry exists. Concurrent recovery requests therefore create at most
    one job.
  - `enqueue_member_purge` raises `PurgeJobTerminalError` for
    `terminal_failed`/`terminal_complete`, returns `True` only when a job is
    confirmed enqueued/queued/in-progress, and returns `False` on Redis
    unavailability or orphaned `job` keys so the API falls back inline.
  - A successful terminal result (`success=True`) is never overwritten; the API
    re-reads DB state (`populate_existing=True`) before returning
    `"already_purged"`, `"skipped_regranted"`, `"skipped_ambiguous_legacy"`, or
    HTTP `503` (`"pending_unavailable"`).
  - Re-granting ingestion consent before a delayed retry executes causes
    `execute_member_purge` to return `"skipped_regranted"`, leaving the active
    grant and member record intact.
- **24-hour monitoring obligations:** Operators must monitor and alert on HTTP
  `503` (`purge: "pending_unavailable"`), `WithdrawalMarkerKeyError` logs,
  `terminal_failed` purge jobs, `skipped_ambiguous` / `skipped_ambiguous_legacy`
  outcomes, retention-sweep rollbacks, and pending `ingestion` withdrawals
  (`withdrawn_at IS NOT NULL AND purged_at IS NULL`) approaching or exceeding
  the 24-hour ADR-013 SLA.

## 8. Deployment, Backup, Recovery & Rollback

1. **Quiesce writers and workers:** Stop existing API writers and workers and
   allow in-flight transactions and purge jobs to finish.
2. **Back up and verify recovery:** Take a PostgreSQL backup and preserve any
   external audit anchor files under `AUDIT_CHECKPOINT_PATH`.
3. **Provision marker keys:** Configure identical
   `WITHDRAWAL_MARKER_HMAC_SECRET`, `WITHDRAWAL_MARKER_KEY_ID`, and (when
   rotating) `WITHDRAWAL_MARKER_PREVIOUS_SECRETS` on both `backend` and `worker`.
4. **Run pre-upgrade inventory:** Execute `python -m app.consents.preflight`
   (zero PII) and archive the JSON counts.
5. **Isolate queued legacy Redis jobs:** Inspect and quarantine pending
   `purge:*` jobs before upgrading.
6. **Apply migrations:** Run `alembic upgrade head` (`-> e6f7a8b9c0d1`) with
   API and worker stopped.
7. **Reconcile unresolved legacy rows:** Resolve each flagged row with
   `reconcile_legacy_withdrawal` until
   `python -m app.consents.preflight --require-migrated` exits `0`.
8. **Activate services:** Start `backend` (entrypoint runs
   `preflight --require-migrated` before `uvicorn`), then start `worker`.
9. **Post-upgrade checks:** Verify `/health`, confirm `preflight` exits `0`,
   run `AuditService.verify` on affected tenants, and verify alerting rules for
   HTTP `503` / pending withdrawal age.

**Rollback:**
- **Preferred (app-only):** Roll back API and worker images while leaving
  `consents.purged_at`, `consents.legacy_unreconciled`, and
  `withdrawal_login_markers` intact (drain queued `purge:*` jobs and verify
  worker argument compatibility first).
- **Schema downgrade (last resort):** Online `alembic downgrade` refuses to
  drop `withdrawal_login_markers` while any row exists (including retired rows)
  unless `ALLOW_LOSSY_MARKER_DOWNGRADE=1` is set after encrypted backup;
  likewise dropping `legacy_unreconciled` or `purged_at` requires
  `ALLOW_LOSSY_CONSENT_DOWNGRADE=1`. Offline `--sql` downgrade bypasses online
  count guards. Note that SQLite migrations create non-partial unique indexes
  for `uq_members_tenant_id` and `uq_consents_tenant_id_member_scope` rather
  than `ALTER TABLE ADD CONSTRAINT`.
