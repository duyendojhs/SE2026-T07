# Privacy & Data Governance Statement

GitHub Project Coach (**SE2026-T07**) is a collaboration coach for student
teams. It reads **metadata only** from repositories the team authorizes,
computes team-level facts, and produces explainable findings, progress
views and cited weekly summaries. It never grades, ranks or scores
individual students.

## 1. Zero-Code Retention Policy

The platform never clones, downloads, analyzes or stores source code,
patches, diffs or blobs. The ingestion allowlist rejects content fields
(`patch`, `diff`, `diff_hunk`, `blob`, `file_content`, `raw_content`,
`body`, `body_html`, `body_text`, `comment_body`, `commit_body`) before
anything is persisted or logged.

## 2. Scope of Metadata Ingestion

The system reads administrative and collaboration metadata via authorized
GitHub REST and GraphQL APIs:

- **Commits**: SHA, author username, timestamp, and **commit subject only**
  (first line). Commit body/footer are never stored. The full commit
  message may be read **transiently in memory** to detect a
  `Co-authored-by:` trailer for the self-declared AI signal; it is
  discarded immediately and never persisted or logged.
- **Issues & Pull Requests**: titles, state transitions (open/closed/
  merged), labels, assignees, requested reviewers, milestone fields and
  lifecycle timestamps.
- **Review Activities**: review submission timestamps, review state, and
  review turnaround latency. Comment bodies are never read or stored;
  only `body_length` and `has_code_block` metadata are kept. Comment
  bodies may be read transiently in memory to classify review depth; the
  text is discarded immediately and never persisted or logged.
- **Pulse survey (optional)**: three **pseudonymous** 1-5 items per week
  (pseudonymous to the server, anonymous to teammates); only team-level
  aggregates are shown when at least 3 members respond. The server never
  exposes `respondent_key`.

## 3. Consent scopes (opt-in only, ADR-013)

Nothing is consented by default: a new member has all three scopes
ungranted. Each member grants or withdraws their own scopes through
`GET/POST /api/v1/tenants/{slug}/me/consents` and
`POST /api/v1/tenants/{slug}/me/consents/{scope}/withdraw`. Scopes are
versioned (currently version 1), and every grant or withdrawal is
recorded in the audit log (`consent.granted` / `consent.withdrawn`;
actor is an HMAC hash, no raw identity).

| Brief item | Scope | What it enables | Effect of withdrawal |
|---|---|---|---|
| (a) | `ingestion` | Processing the member's personal metadata (logins on issues, PRs, reviews, comments, commits) | Deletes/anonymizes the member's personal data: pulse responses deleted, logins on activity metadata cleared, member row anonymized, consents withdrawn, and a tenant-scoped keyed HMAC login marker persisted (pseudonymous personal data, never raw login/email/display name/GitHub ID) so login-only payloads cannot re-attribute the withdrawn login. Unsupported free-text Git `name`/`email` fields are minimized on intake and redaction. Enqueued to the worker immediately (inline if the worker/Redis is unavailable) with a 24-hour retention-sweep backstop; if marker key configuration is unavailable or a prior purge job is terminal-failed, withdrawal intent is persisted and the endpoint returns HTTP `503` (`pending_unavailable`, retryable). |
| (b) | `contribution_map` | Showing the member's raw activity counts (PRs opened, reviews, issues closed, commits) on the contribution map and graph | The member's row disappears immediately from the contribution map, graph and readiness views; team dashboards, findings and exports stay available. |
| (c) | `ai_signal` | Workspace-wide AI annotation flag; when on, self-declared AI signals (branch prefix, `Co-authored-by` trailer) annotate PRs/commits and `review_too_fast` findings may carry an `ai_annotation` | The workspace flag turns off, stored `ai_signal`, `ai_signal_reason` and `ai_coauthored` values are cleared for the tenant, and rules rerun without annotations. `review_too_fast` still fires, with no AI annotation. Re-granting does not backfill signals until the next sync. |

Re-granting after withdrawal creates a new consent record and keeps the
previous history (withdrawn rows stay for audit). A grant is explicit and
idempotent: repeating an active grant does not create duplicates.

## 4. AI flag needs every member

The workspace AI annotation flag (scope c) is **on only when every active
member of the tenant holds an active scope-c grant**. A single member
withdrawing turns the flag off for the whole workspace, clears stored
self-declared signals and makes rule evaluation proceed without AI
annotations. A new member who has not yet opted in keeps the flag off.

The AI signal is **self-declared** (branch naming convention such as
`ai/...` or a `Co-authored-by` trailer). It is a conversation aid for the
team's own review-depth discussions, **not** evidence for discipline,
grading or misconduct accusations, and it is never turned into a
per-person score or finding.

## 5. Explainability and impartiality

- All findings and risk alerts are **team-, repo- or module-level** and
  built from code-computed facts. Findings never name an individual as the
  problem and carry no per-person score, rank or composite.
- The contribution map is symmetric: raw counts per member, sorted
  alphabetically by login (never by total), with no total column, no
  score and no ranking. Bot logins never appear.
- The weekly summary LLM (when enabled) only narrates numbered facts
  computed in code. It receives no logins, bodies, diffs or content, its
  output is validated for citations, sourced numbers and person-targeting
  language, and any provider failure or invalid output falls back to a
  deterministic template built from the same facts. The LLM is off by
  default.

## 6. Audit logging & security

Every GitHub API interaction, rule evaluation, consent change and
analytical computation is recorded in an append-only audit log table
(`audit_logs`). Entries are linked by a per-tenant SHA-256 hash chain with
periodic checkpoints; they are archived, never deleted mid-chain. Audit
entries store an HMAC actor hash, action, resource, and request hash, not
raw request payloads. Multi-tenant isolation is enforced on every
business query by filtering `tenant_id` from the authenticated session.
GitHub authentication uses the GitHub App (short-lived installation
tokens); long-term personal access tokens are never stored in the
database. The platform never uses per-person productivity scores or
rankings.

## 7. Retention & deletion

- Raw webhook events: 30 days, then aggregate only.
- Pulse responses: 90 days; only team-level aggregates are retained.
- Metrics and summaries: 1 year.
- Findings: soft-deleted after 1 year (row kept with `deleted_at`).
- Commit/comment activity metadata: 1 year, then logins anonymized (rows
  kept so aggregates survive). Commit bodies and comment bodies are never
  stored.
- Audit entries: kept as the append-only chain with checkpoints; never
  deleted mid-chain.
- Personal data withdrawal (scope a) and deletion requests: completed
  within 24 hours, with the daily retention sweep as a backstop. If the
  worker/Redis is unavailable the purge runs inline during the withdrawal
  request (or returns HTTP `503` `pending_unavailable` while preserving the
  withdrawal intent if marker key configuration is unavailable). Post-purge
  suppression retains only a tenant-scoped keyed HMAC-SHA256 login marker
  (pseudonymous personal data, not anonymous; no raw login, email, display
  name, or GitHub ID). Audit keeps only the HMAC actor hash. Detailed lifecycle,
  key rotation, and recovery rules live in
  [`docs/02-architecture/consent-withdrawal-lifecycle.md`](docs/02-architecture/consent-withdrawal-lifecycle.md).

## 8. Legal reference

This statement is written to align with the spirit of Vietnam's
Personal Data Protection Decree (Decree 13/2023/ND-CP) and the EU GDPR
principles of data minimization, purpose limitation, consent and the
right to erasure/withdrawal. It is a project-level engineering statement
for the SE2026-T07 course, **not legal advice**; consult qualified counsel
before any production deployment.
