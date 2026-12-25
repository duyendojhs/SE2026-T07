# Privacy & Data Governance Statement

GitHub Project Coach (**SE2026-T07**) is a collaboration coach for student
teams. It reads **metadata only** from repositories the team authorizes,
computes team-level facts, and produces explainable findings, progress
views and cited weekly summaries. It never grades, ranks or scores
individual students.

## 1. Zero-Code Retention Policy

The platform never clones, downloads, analyzes or stores source code,
patches, diffs or blobs. The ingestion allowlist blocks content endpoints
(`/contents`, `/git/blobs`, `/compare`, `/pulls/{n}/files`, `/actions`)
and drops forbidden content and credential fields (`patch`, `diff`,
`diff_hunk`, `blob`, `file_content`, `raw_content`, `body`, `body_html`,
`body_text`, `comment_body`, `commit_body`, `content`, `encoded_content`,
`message`, `authorization`, `token`, `access_token`, `refresh_token`,
`private_key`, `client_secret`, `password`, `secret`) before persistence
or logging.

## 2. Scope of Metadata Ingestion

The system reads administrative and collaboration metadata via authorized
GitHub REST and GraphQL APIs:

- **Commits**: SHA, author login (or commit author name when GitHub does
  not resolve a login), timestamp, and **commit subject only** (first
  line, max 200 characters). Commit body/footer are never stored. The full
  commit message may be read **transiently in memory** to detect any
  `Co-authored-by:` trailer (which may include human co-authors as well
  as AI tools); it is discarded immediately and never persisted or logged.
  Backfill forces `ai_coauthored` to `false` when the workspace AI flag
  is off. Raw commit snapshots omit `commit.verification.payload`,
  `commit.verification.signature`, and nested `commit.author`/`committer`
  `name`/`email` copies before hashing.
- **Issues & Pull Requests**: titles, state transitions (open/closed/
  merged), labels, assignees, milestone fields, lifecycle timestamps,
  and GraphQL changed-file metadata (`path`, `additions`, `deletions`
  only — never patches or file contents).
- **Review Activities**: review submission timestamps, review state, and
  review turnaround latency. Comment bodies may be processed transiently
  in memory to derive metadata such as comment length (`body_length`) and
  the presence of code blocks (`has_code_block`). The original text is
  discarded and is not persisted or logged. Review-depth evaluation uses
  comment counts and approval timing, not comment text.
- **Pulse survey (optional, separate consent)**: three **pseudonymous**
  1-5 items per week stored with an HMAC `respondent_key` (pseudonymous to
  the server, which can recompute it for withdrawal deletion; anonymous to
  teammates and never exposed by any API). Only members with an active
  `pulse` consent grant can submit. Only team-level aggregates are shown
  when at least 3 members respond. Submissions emit `pulse.submitted`
  audit rows with an HMAC actor hash.

## 3. Consent scopes (opt-in only, ADR-013)

Nothing is consented by default: a new member has all four scopes
ungranted. Each member grants or withdraws their own scopes through
`GET/POST /api/v1/tenants/{slug}/me/consents` and
`POST /api/v1/tenants/{slug}/me/consents/{scope}/withdraw`. Scopes are
versioned (currently version 1), and every grant or withdrawal is
recorded in the audit log (`consent.granted` / `consent.withdrawn`;
actor is HMAC-hashed and `resource` is `consent:<scope>`).

| Brief item | Scope | What it enables | Effect of withdrawal |
| --- | --- | --- | --- |
| (a) | `ingestion` | Processing and storing the member's GitHub login on ingested activity metadata (issues, PRs, reviews, comments, commits) and raw events. **Opt-in enforcement (ADR-013, #271):** requires an active `ingestion` grant; members who have never granted this scope and external non-member / never-signed-in actors are treated as unconsented and have their logins redacted on incoming backfill and webhooks (bots and organization accounts are out of scope). Team-level aggregate metrics and findings continue working; login-based views (`contribution_map`, `collaboration_graph`, `readiness`, `review_concentration`) omit unattributed records. Granting later does not retroactively restore already-redacted records; a subsequent sync records logins going forward. | **Policy target:** delete/anonymize the member's personal data within 24 hours (pulse responses deleted, matching logins on activity metadata cleared, member login replaced with `withdrawn-<sha256(member_id)[:12]>`, display name cleared, membership deactivated, consents withdrawn, and tenant-scoped HMAC login markers persisted before anonymizing the login; internal member ID and GitHub account ID remain on the membership record). **Incoming-data filtering** (distinct from purging stored records): issue, pull request, review, comment and commit backfill plus webhook intake (before raw storage and hashing) and webhook processing/replay filter unconsented actors (never granted, withdrawn, and non-member actors; only active grants retain personal logins). Trusted positive GitHub user IDs take precedence over login strings; when an ID is missing, active tenant-scoped HMAC markers and pending-withdrawal logins block withdrawn actors while only active-consent member logins (or active re-grant markers) are retained strictly prospectively (never display names, never historical ownership inference). Active re-grants are respected (markers for re-granted members are skipped for future syncs, without restoring already-redacted records). Missing, invalid or mismatched required HMAC keys fail closed. Paginated backfill for issues, pull requests, reviews and comments commits per page to release locks between network requests, so if a later page fails earlier sanitized pages stay committed and retries may append repeated sanitized raw snapshots. **Stored-record purge limits:** withdrawal purge can clear `Issue.closed_by_login` as well as author, reviewer and assignee logins. Trusted tenant-scoped per-role GitHub ID evidence from surviving `RawEvent` records (excluding unapplied webhook events) takes precedence over exact legacy login fallback. After a re-grant and repeat withdrawal without signing in again (when `member.login` is already anonymized to the placeholder), only activity supported by surviving tenant-scoped GitHub ID evidence with matching role and login can be cleared; when that evidence is missing, expired (30-day raw retention), ID-less, or belongs to unrelated actors—including commits seen only via PR backfill without matching `backfill.commit` evidence—activity can remain unpurged. On repeat withdrawal with an anonymized login, the purge emits a non-PII warning and records `attribution_evidence: "unavailable"` in the audit payload only if no trusted evidence remains for the member. Partial gaps can go unreported. Historical `RawEvent` payloads (retained up to 30 days) and ambiguous Git commit author names stored without a GitHub login are also not cleared by the purge. |
| (b) | `contribution_map` | Showing the member's raw activity counts (PRs opened, reviews, issues closed, commits) on the contribution map and graph | The member's row disappears immediately from the contribution map, graph and readiness views; team dashboards, findings and exports stay available. |
| (c) | `ai_signal` | Workspace-wide AI annotation flag; when on, self-declared AI signals (branch prefix, `Co-authored-by:` trailer, or bot author) annotate PRs/commits and `review_too_fast` / `module_coverage_risk` findings may carry an `ai_annotation` | The workspace flag turns off, stored `ai_signal`, `ai_signal_reason` and `ai_coauthored` values are cleared for the tenant, and rules rerun without annotations. `review_too_fast` still fires without an AI annotation. Known gap: `pull_request` webhook normalization does not yet gate stored `ai_signal` columns on consent (rule annotations remain gated at evaluation time). Re-granting does not backfill signals until the next sync. |
| (d) | `pulse` | Submitting the optional weekly pseudonymous pulse survey (`POST /api/v1/tenants/{slug}/pulse/responses` requires an active `pulse` grant; returns 403 without it). Team aggregates (`GET .../pulse/aggregate`) stay readable by tenant roles and remain subject to the `n >= 3` floor. | The member's pulse rows are deleted immediately by recomputing respondent keys; aggregates recompute and may drop below the reporting floor and be suppressed. Re-granting does not restore past answers. On rollout of this scope, pulse responses collected before separate consent existed were purged by a data migration. Withdrawing `ingestion` still purges pulse rows as part of personal-data deletion; withdrawing `pulse` does not affect activity metadata. |

Re-granting after withdrawal creates a new consent record and keeps the
previous history (withdrawn rows stay for audit). A grant is explicit and
idempotent: repeating an active grant does not create duplicates.

## 4. AI flag needs every member

The workspace AI annotation flag (scope c) is **on only when every active
member of the tenant holds an active scope-c grant**. A single member
withdrawing turns the flag off for the whole workspace, clears stored
self-declared signals and makes rule evaluation proceed without AI
annotations. A new member who has not yet opted in keeps the flag off.

The AI signal uses **self-declared or account indicators**: branch
prefixes (`copilot/`, `claude/`, `codex/`, `cursor/`, `chatgpt/`), any
`Co-authored-by:` trailer (which may include human co-authors), or bot
authors (`reason: "bot"`). It is a conversation aid for the team's own
review-depth discussions, **not** evidence for discipline, grading or
misconduct accusations, and it is never turned into a per-person score or
rank.

## 5. Explainability and impartiality

- Findings are **team-, repo-, module-, or PR-level** (for
  `review_too_fast`, which links to the PR for team review and never
  names a person in the finding title or adds a per-person score;
  external GitHub PR links can still reveal authorship).
- The contribution map is symmetric: raw counts per member, sorted
  alphabetically by login (never by total), with no total column, no
  score and no ranking. Bot logins never appear.
- The weekly summary LLM (when enabled) only narrates numbered facts
  computed in code. It receives no logins, bodies, diffs or content, its
  output is validated for citations, sourced numbers and a fixed denylist
  of negative person-targeting phrases, and any provider failure or
  invalid output falls back to a deterministic template built from the
  same facts. The LLM is off by default (`LLM_ENABLED=false`).

## 6. Audit logging & security

Key state-changing and ingestion events (backfill pages for issues, PRs
and commits; webhooks; rule evaluations; consent grants/withdrawals;
retention runs; member purges; pulse submissions; finding
acknowledgements; agreements/interventions; and installation connect/deny
events) are recorded in an append-only audit log table (`audit_logs`).
Read-only analytical views and `reviews`/`comments`/`pr_files`/
`pr_commits` fetches are not individually audited. Entries are linked by
a per-tenant unkeyed SHA-256 hash chain with periodic checkpoints (`entry #1` and
every 1,000 entries). ORM listeners block update/delete operations, and
verification checks entry hash links and the latest checkpoint (including external
checkpoint anchor checks when `AUDIT_CHECKPOINT_PATH` is configured); because
checkpoints are periodic and entry hashes are unkeyed, someone with direct database
write access could rewrite or remove entries after the latest checkpoint without
verification detecting it.
Automated archive export and restore-drill tooling (ADR-012) are planned
and not yet implemented. Audit entries store an HMAC actor hash, action, unhashed `resource`,
and request hash, not raw request payloads. For consent events,
`resource` is `consent:<scope>`; for `member.personal_data_purged`,
`resource` retains the internal member ID (`member:<id>`), which is
returned by `GET /api/v1/tenants/{slug}/audit` to authorized tenant
roles (`owner`, `member`, `viewer`). `github_id` is not returned by that
endpoint. Multi-tenant
isolation is enforced at the application layer by filtering `tenant_id`
from the authenticated session. GitHub authentication uses the GitHub App
(short-lived installation tokens); long-term personal access tokens are
never stored in the database. Automated tests currently run on SQLite;
PostgreSQL and live production configuration require separate deployment
verification.

## 7. Retention & deletion

- Raw ingested/webhook events (`raw_events`): hard-deleted after 30 days
  (no separate persisted aggregate table is created during deletion).
- Pulse responses: hard-deleted after 90 days, and immediately when the
  member withdraws `pulse` consent (or on ingestion-withdrawal purge) (no
  separate persisted aggregate table is created during deletion).
- Metrics and summaries: 1 year.
- Findings: soft-deleted after 1 year (row kept with `deleted_at`).
- Commit/comment/issue/PR activity metadata: 1 year, then
  `author_login`/`reviewer_login` fields are anonymized (rows kept so
  aggregates survive). Follow-up is needed for `Issue.assignee_logins`
  and `Issue.closed_by_login` in the 1-year sweep. Commit bodies and
  comment bodies are never stored.
- Audit entries: exempt from retention purges and kept as the append-only
  hash chain with checkpoints; never deleted mid-chain.
- Personal data withdrawal (scope a) and deletion requests: **policy
  target is completion within 24 hours**. Current implementation
  enqueues a worker purge job (with inline fallback when the
  worker/Redis is unavailable), runs a 15-minute pending-purge recovery
  sweep (with 18-hour warning and 24-hour overdue logging and a
  process-local cursor), and uses the daily retention sweep (`03:17`)
  as a backstop. Automated tests verify mocked enqueueing, inline
  fallback, direct sweep execution, and isolated PostgreSQL/Redis
  integration runs; these checks do not guarantee wall-clock completion
  within 24 hours during live outages, repeated worker restarts or key
  misconfiguration. Incoming backfill (issues, pull requests, reviews,
  comments, commits) and webhook intake/processing/replay filter
  unconsented actors (never granted, withdrawn, and non-member actors)
  using GitHub IDs first and active-consent logins plus active
  tenant-scoped HMAC markers (or pending-withdrawal logins) when IDs are
  missing; active re-grants are respected for future syncs, required key
  errors fail closed, and per-page backfill retries may append repeated
  sanitized raw snapshots. Separately, purging already-stored records
  can clear `Issue.closed_by_login` as well as author, reviewer and
  assignee logins. Trusted tenant-scoped per-role GitHub ID evidence
  from surviving `RawEvent` records (excluding unapplied webhook
  events) takes precedence over exact legacy login fallback. After a
  re-grant and repeat withdrawal without signing in again (when
  `member.login` is already replaced with the placeholder), only
  activity supported by surviving tenant-scoped GitHub ID evidence
  with matching role and login can be cleared; when that evidence is
  missing, expired, ID-less, or belongs to unrelated actors—including
  commits seen only via PR backfill without matching `backfill.commit`
  evidence—activity can remain unpurged. On repeat withdrawal with an
  anonymized login, the purge emits a non-PII warning and records
  `attribution_evidence: "unavailable"` in the audit payload only if no
  trusted evidence remains for the member. Partial gaps can go
  unreported. Historical `RawEvent` payloads (retained up to 30 days) and
  ambiguous Git commit author names stored without a GitHub login
  remain outside this purge (remaining stored-record purge gaps are
  tracked in #177).
  Withdrawal persists tenant-scoped HMAC login markers before
  replacing the member login, clears the display name and deactivates
  the membership record. The internal member ID and GitHub account ID
  remain in the membership record. Audit actors are HMAC-hashed
  (`member:<id>` for consent events, `system:retention` for purges).
  Consent events store `consent:<scope>` in `resource`, whereas the
  purge event also retains the internal member ID (`member:<id>`) in
  its `resource` field (returned by the tenant-scoped audit API to
  authorized tenant roles; `github_id` is not returned by that
  endpoint).

## 8. Legal reference

This statement is written to align with the spirit of Vietnam's
Personal Data Protection Decree (Decree 13/2023/ND-CP) and the EU GDPR
principles of data minimization, purpose limitation, consent and the
right to erasure/withdrawal. It is a project-level engineering statement
for the SE2026-T07 course, **not legal advice**; consult qualified counsel
before any production deployment.

## 9. Web statement

Local demo page (no permanent production deployment URL is configured
yet): [Open the privacy statement in the local demo](http://localhost:3000/privacy)
