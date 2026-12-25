# Data Model — GitHub Project Coach (SE2026-T07)

**Status:** matches the live schema in `backend/app/models.py` + migrations through `c1d2e3f4a5b6`. Tables not yet in code are listed separately - never drawn as existing.
**Related:** [`architecture.md`](architecture.md) · [`consent-withdrawal-lifecycle.md`](consent-withdrawal-lifecycle.md) · [`../../docs/BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) §4 · [`../../PRIVACY.md`](../../PRIVACY.md)

## 1. ERD (current schema)

```mermaid
erDiagram
  TENANTS ||--o{ INSTALLATIONS : has
  TENANTS ||--o{ REPOSITORIES : owns
  TENANTS ||--o{ MEMBERS : has
  TENANTS ||--o{ ISSUES : has
  TENANTS ||--o{ PULL_REQUESTS : has
  TENANTS ||--o{ FINDINGS : has
  TENANTS ||--o{ AUDIT_LOGS : has
  REPOSITORIES ||--o{ ISSUES : contains
  REPOSITORIES ||--o{ PULL_REQUESTS : contains
  REPOSITORIES ||--o{ COMMITS : contains
  REPOSITORIES ||--o{ RAW_EVENTS : receives
  REPOSITORIES ||--o| SYNC_CURSORS : tracks
  PULL_REQUESTS ||--o{ PR_REVIEWS : reviewed_by
  PULL_REQUESTS ||--o{ COMMITS : merged_commits
  PULL_REQUESTS ||--o{ FINDINGS : flagged
  AUDIT_LOGS ||--o{ AUDIT_CHECKPOINTS : checkpointed_by
  TENANTS {
    uuid id PK
    string slug UK
    string name
    string timezone
    datetime deleted_at
  }
  INSTALLATIONS {
    uuid id PK
    uuid tenant_id FK
    int installation_id
    string account_login
    bool suspended
  }
  REPOSITORIES {
    uuid id PK
    uuid tenant_id FK
    uuid installation_id FK
    int github_id
    string full_name
    string default_branch
    string sync_status
    datetime last_synced_at
    datetime sync_started_at
    datetime sync_heartbeat_at
    uuid sync_owner_token
  }
  MEMBERS {
    uuid id PK
    uuid tenant_id FK
    int github_id
    string login
    string role
    bool active
  }
  ISSUES {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    int github_id
    int number
    string title
    string previous_title
    uuid title_change_sync_id
    string state
    string author_login
    json assignee_logins
    json labels
    datetime closed_at
    string closed_by_login
    int milestone_number
    string milestone_title
    bool is_stale
  }
  PULL_REQUESTS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    int github_id
    int number
    string state
    bool is_draft
    int additions
    int deletions
    int changed_files
    datetime merged_at
  }
  PR_REVIEWS {
    uuid id PK
    uuid tenant_id FK
    uuid pr_id FK
    string reviewer_login
    string state
  }
  COMMENTS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    string parent_type
    int parent_id
    int body_length
    bool has_code_block
  }
  COMMITS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    string sha
    string message_subject
    uuid pr_id FK
  }
  FINDINGS {
    uuid id PK
    uuid tenant_id FK
    uuid repo_id FK
    string rule_id
    int rule_version
    string severity
    string confidence
    float priority_score
    string status
    json evidence_json
    json metrics_json
    string dedupe_key UK
  }
  AUDIT_LOGS {
    uuid id PK
    uuid tenant_id FK
    string actor_hash
    string action
    string prev_hash
    string entry_hash UK
  }
  AUDIT_CHECKPOINTS {
    uuid id PK
    uuid tenant_id FK
    uuid upto_entry_id FK
    string hash
  }
```

Supporting tables without drawn relations: `raw_events` (filtered payload + `payload_hash`), `sync_cursors` (backfill resume cursor/ETag), `processed_deliveries` (PK `delivery_id`, webhook dedupe), `metrics_daily`, `agreements`, `interventions`, `pulse_responses`, `summaries`.

## 2. Table-name mapping

| Contract/guide | Code (`__tablename__`) | Note |
|---|---|---|
| `repos` | `repositories` | Keep current code |
| `reviews` | `pr_reviews` | Keep current code |

## 3. Stored vs forbidden fields

**Never store:** `patch`, `diff`, `blob`, `file_content`, `raw_content`, `body`, `body_html`, `body_text`, `comment_body`, `commit_body`, `diff_hunk`, full `commit.message` in storage columns, `respondent_key` in API responses.

**Process transiently, then discard:** commit messages (keep only `message_subject` ≤ 200 chars and boolean `commit.ai_coauthored` when a trailer exists), issue/PR/comment bodies (keep only `body_length`, `has_code_block`). `strip_payload()` runs before DB and before logs; derived values are computed **before** stripping.

| Group | Stored | Never stored |
|---|---|---|
| Issue | ID, number, title, state, author, assignees, labels, timestamps | `body` |
| Pull request | ID, number, title, state, size (`additions`/`deletions`/`changed_files`), base/head SHA, draft/merged timestamps | `body`, `patch`, `diff` |
| Review | State, reviewer, submitted_at | Review content, `diff_hunk` |
| Comment | `body_length`, `has_code_block`, parent ref | Comment content |
| Commit | SHA, timestamp, `message_subject`, `ai_coauthored` | Body/trailer/diff |
| Finding | `rule_id`, `rule_version`, `severity`, `confidence`, `priority_score`, `evidence_json`, `metrics_json`, `dedupe_key` | Login/email of any person; person-level findings |
| Audit | Pseudonymous `actor_hash`, action, resource, hash chain | Login/email in audit |

## 4. Tenant isolation

- Every business table carries `tenant_id` (except global tables such as `processed_deliveries`, used as a global dedupe PK).
- `tenant_id` is resolved from session + URL; client-supplied values are never trusted.
- Required test: two tenants cannot see each other's data. Current state: covered for auth/install ownership, repos, issues, PRs, reviews, findings, dashboard/progress, summary, consents, the contribution map, retention/purge and audit (`test_tenant_isolation.py`, `test_closed_by_attribution.py`, `test_consents_api.py`). Keep a case for every new `tenant_id` table (NFR-12).

## 5. Retention

| Data | Retention |
|---|---|
| Raw event | 30 days |
| Issue/PR/review/commit metadata | 1 year |
| Metric, finding, summary | 1 year |
| Audit log | 1 year, archive + checkpoint anchored outside DB; never delete single entries |
| Pulse response | 90 days, aggregate only at `n ≥ 3` |
| Personal data on request | Deleted/anonymized within 24h, recorded in audit |

## 6. Schema additions delivered after S1

| Table/column | Purpose | Migration |
|---|---|---|
| `pr_files` (per-file path/additions/deletions) | Readiness/module coverage without code content | `d9e2f3a4b5c6` |
| `findings.deleted_at` (soft delete) | Retention without hard delete | `e1a2b3c4d5e6` |
| `commit.ai_coauthored`, `pr.ai_signal`, `pr.ai_signal_reason` | Self-declared AI annotation gated by consent (c) | `b7e4a91c2d08` |
| `consents` history + active-scope unique index | Grant/withdraw audit trail | `b7e4a91c2d08`, `f2b3c4d5e6f7` |
| `issues.milestone_*` | Milestone completion and `scope_change` | `f2b3c4d5e6f7` |
| `issues.closed_by_login` | Closer attribution for the contribution map | `a3b4c5d6e7f8` |
| `consents.purged_at` (`TIMESTAMPTZ NULL`) | Durable per-withdrawal purge completion timestamp + `ck_consents_purged_requires_withdrawn` | `c4d5e6f7a8b9` |
| `consents.legacy_unreconciled` (`BOOLEAN NOT NULL DEFAULT FALSE`) | Durable marker for pre-migration withdrawn ingestion rows awaiting explicit reconciliation + `ck_consents_legacy_unreconciled_state` | `d5e6f7a8b9c0` |
| `withdrawal_login_markers` | Tenant-scoped keyed HMAC-SHA256 login markers (pseudonymous personal data, not anonymous) preventing login-only re-attribution after withdrawal purge | `f7a8b9c0d1e2` |
| `issues.previous_title`, `issues.title_change_sync_id` | Local issue title undo snapshot fields | `a8d7c6e5f401` |
| `repositories.sync_started_at` | Stale-sync recovery timestamp | `b9e8d7c6a502` |
| `repositories.sync_heartbeat_at`, `repositories.sync_owner_token` | Exclusive sync ownership fencing + heartbeat (`#347`) | `c1d2e3f4a5b6` |

### `consents` constraints & partial indexes (`scope_item = "ingestion"`)

Valid combinations for `ingestion` rows:
- Active grant: `withdrawn_at IS NULL`, `purged_at IS NULL`, `legacy_unreconciled = FALSE`.
- Unresolved legacy withdrawal: `withdrawn_at IS NOT NULL`, `purged_at IS NULL`, `legacy_unreconciled = TRUE`.
- Ordinary pending withdrawal: `withdrawn_at IS NOT NULL`, `purged_at IS NULL`, `legacy_unreconciled = FALSE`.
- Completed withdrawal: `withdrawn_at IS NOT NULL`, `purged_at IS NOT NULL`, `legacy_unreconciled = FALSE`.

Key constraints and indexes:
- `uq_consents_active_scope`: unique `(member_id, scope_item, consent_version) WHERE withdrawn_at IS NULL`.
- `ck_consents_purged_requires_withdrawn`: `purged_at IS NULL OR withdrawn_at IS NOT NULL`.
- `ck_consents_legacy_unreconciled_state`: `NOT legacy_unreconciled OR (scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL)`.
- `ix_consents_pending_ingestion_purge`: `(tenant_id, member_id) WHERE scope_item = 'ingestion' AND withdrawn_at IS NOT NULL AND purged_at IS NULL AND NOT legacy_unreconciled`.

### `withdrawal_login_markers` (pseudonymous personal data)

Stores keyed HMAC-SHA256 digests of normalized withdrawn logins
(`strip().lower()`), never raw logins, emails, display names, or GitHub numeric
IDs. Classified as **pseudonymous personal data (not anonymous)**.

Columns: `id`, `tenant_id`, `member_id`, `source_consent_id` (nullable),
`source_consent_scope` (nullable `VARCHAR(32)`), `key_id` (`VARCHAR(32)`),
`key_fingerprint` (`VARCHAR(64)`), `login_hmac` (`VARCHAR(64)`), `created_at`,
`retired_at` (nullable).

Constraints and indexes:
- Parent unique keys: `uq_members_tenant_id` on `members(tenant_id, id)` and
  `uq_consents_tenant_id_member_scope` on `consents(tenant_id, id, member_id, scope_item)`
  (created as unique constraints on PostgreSQL and unique indexes on SQLite).
- Composite FKs: `fk_wlm_tenant_member` -> `members(tenant_id, id)` and
  `fk_wlm_tenant_consent_member_scope` -> `consents(tenant_id, id, member_id, scope_item)`.
- `ck_wlm_source_consent_tuple`: both `source_consent_id` and
  `source_consent_scope` are `NULL` (manual purge), or both are non-`NULL` with
  `source_consent_scope = 'ingestion'`.
- Format CHECKs on PostgreSQL (regex) and SQLite (`GLOB`): `ck_wlm_key_id_format`,
  `ck_wlm_login_hmac_hex`, `ck_wlm_key_fingerprint_hex`.
- Partial unique indexes: `uq_wlm_with_consent` (`WHERE source_consent_id IS NOT NULL`)
  and `uq_wlm_no_consent` (`WHERE source_consent_id IS NULL`).
- Partial active lookup indexes: `ix_wlm_tenant_active_lookup` and
  `ix_wlm_tenant_member_active` (`WHERE retired_at IS NULL`).
- Migration `f7a8b9c0d1e2` chains from merged revision `e6f7a8b9c0d1` and
  checks before any DDL write that prerequisite tables (`audit_logs`,
  `members`, `consents`) exist and that no incompatible draft schema is
  present (existing `withdrawal_login_markers`, missing `audit_logs.seq`,
  missing `consents.purged_at` / `legacy_unreconciled`, or pre-existing parent
  unique keys). Offline downgrade (`--sql`) is refused regardless of
  `ALLOW_LOSSY_MARKER_DOWNGRADE` because row counts cannot be checked before
  emitting destructive DDL; run downgrade online, and downgrading a non-empty
  table requires `ALLOW_LOSSY_MARKER_DOWNGRADE=1` after backup.

Full state transitions, reconciliation dispositions, and rollout procedures live in [`consent-withdrawal-lifecycle.md`](consent-withdrawal-lifecycle.md).
