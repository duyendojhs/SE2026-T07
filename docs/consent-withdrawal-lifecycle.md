# Consent Withdrawal Lifecycle & Purge Completion (#177)

This document describes the durable purge-completion model introduced by
Alembic revision `c4d5e6f7a8b9` (`consents.purged_at`, parent `a3b4c5d6e7f8`)
in PR #180.

## State Machine (`scope_item = "ingestion"`)

| State | `withdrawn_at` | `purged_at` | Authorization (`ensure_member`) | Purge eligibility (worker / sweep) |
|---|---|---|---|---|
| `ACTIVE_GRANT` | `NULL` | `NULL` | `"active"` (refresh allowed) | `"regranted"` (skip; never purge/stamp) |
| `WITHDRAWN_PENDING_PURGE` | `NOT NULL` | `NULL` | `"withdrawn"` (block refresh) | `"withdrawn"` (eligible) |
| `WITHDRAWN_PURGED` | `NOT NULL` | `NOT NULL` | `"withdrawn"` (block refresh) | `"already_purged"` (no-op) |
| Invalid (forbidden) | `NULL` | `NOT NULL` | Raises `InvalidConsentStateError` | Raises `InvalidConsentStateError` |

The invalid state is enforced both at the database layer
(`CHECK ck_consents_purged_requires_withdrawn`) and in
`backend/app/consents/service.py` (`_load_ingestion_history`).

## Key Rules

- **Separate authorization vs. purge eligibility:** `ingestion_authorization_state`
  keeps profile refresh blocked across both `WITHDRAWN_PENDING_PURGE` and
  `WITHDRAWN_PURGED` (F03). `ingestion_purge_eligibility` ensures a completed
  generation is never replayed (F06) and a newer active grant is never revoked
  by a delayed job (F04).
- **Partial index:** `ix_consents_pending_ingestion_purge` indexes
  `(tenant_id, member_id)` where
  `scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL`.
  The daily retention sweep queries this state directly instead of filtering
  `Member.active == True`, so cycle-2 withdrawals by inactive members are
  purged cleanly (F05).
- **Atomicity:** `execute_member_purge` runs under `lock_member`
  (`SELECT ... FOR UPDATE` with `populate_existing=True`), reloads consent
  history, deletes Pulse rows, anonymizes logins, stamps `purged_at` on covered
  `ingestion` rows, appends one `member.personal_data_purged` audit record
  (with `purged_consent_ids` UUIDs included in the hashed `request_payload` /
  `request_hash`, not stored plaintext, and no PII), and commits atomically (or
  flushes inside `run_retention`). Any error rolls back the entire unit of work.
- **Manual purge:** `purge_member_personal_data` stamps both `withdrawn_at` and
  `purged_at` on any active `ingestion` row it withdraws (and `purged_at` on any
  pending `ingestion` row), while setting only `withdrawn_at` on unrelated scopes
  (`contribution_map`, `ai_signal`).
- **Legacy 2-argument worker jobs:** When `withdrawn_consent_id` is omitted,
  jobs execute only if there is exactly one pending withdrawal and no active
  grant; multiple pending rows return `skipped_ambiguous`.

## Legacy Data Safety

The migration is **schema-only** (`purged_at` is nullable with no default).
Pre-existing `withdrawn_at IS NOT NULL` rows are never auto-marked purged and
never auto-purged inside Alembic.

- Before enabling automated sweeps on populated databases, run
  `inventory_ingestion_withdrawals(session)` (zero-PII aggregate counts only).
- In `run_retention`, inactive members whose withdrawal rows have **no**
  `purged_at` completion marker on any generation are skipped with
  `skipped_ambiguous_legacy` and preserved for operator reconciliation.

## Deployment Ordering

1. Run `inventory_ingestion_withdrawals` and take a database backup.
2. Quiesce/stop old workers (allow in-flight purge jobs to finish).
3. Run `alembic upgrade head` (`a3b4c5d6e7f8` -> `c4d5e6f7a8b9`).
4. Deploy and start the new API (`backend`).
5. Deploy and start the new `worker` (handles both 2-arg and 3-arg jobs).
6. Drain queued legacy jobs and re-run `inventory_ingestion_withdrawals`.

## Rollback

- **Preferred (app-only):** Roll back API/worker images while leaving
  `consents.purged_at` in place. Drain 3-arg `purge:*` jobs before rolling back
  to any pre-`3a58936` worker.
- **Schema downgrade:** `alembic downgrade a3b4c5d6e7f8` refuses to run when any
  row has `purged_at IS NOT NULL` unless `ALLOW_LOSSY_CONSENT_DOWNGRADE=1` is
  set explicitly after backup/export.

## Scope Boundary (PR 2)

`consents.purged_at` tracks purge completion of each consent withdrawal
generation. It does **not** prevent GitHub backfill (F01) or webhook intake
(F02) from re-ingesting logins after withdrawal, nor does it remediate
historical `RawEvent` rows. Those belong to PR 2 (tenant-scoped HMAC withdrawal
markers).
