# Data Model — GitHub Project Coach (SE2026-T07)

**Status:** matches the live schema in `backend/app/models.py` + migrations through `d5e6f7a8b9c0`. Tables not yet in code are listed separately - never drawn as existing.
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

Full state transitions, reconciliation dispositions, and rollout procedures live in [`consent-withdrawal-lifecycle.md`](consent-withdrawal-lifecycle.md).
