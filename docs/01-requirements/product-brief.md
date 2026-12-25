# SE2026-T07 — GitHub Project Coach

## Product Brief

| | |
|---|---|
| **Topic Code** | AI-03 — GitHub Project Coach for student teams |
| **Team** | SE2026-T07 — Entropy |
| **Version** | 1.2 — 2026-12-10 |
| **Document Type** | Product brief: original requirements, features, infrastructure, data, AI, outputs, acceptance criteria |
| **Plan / Traceability** | [`docs/traceability.md`](../traceability.md) |
| **Technical Source of Truth** | [`docs/BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) and [`docs/adr/`](../adr/) |
| **Build Contract** | [`docs/BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) |
| **Privacy Policy** | [`PRIVACY.md`](../../PRIVACY.md) |

> **How to read.** This document describes **what the product must achieve**, not day-to-day sprint progress. Sprint labels, implementation status, and change logs live in the traceability matrix and handoff docs. If anything conflicts with the instructor's original topic requirements, the original requirements win.

---

## 1. Original Requirements (from the Instructor's Excel Sheet)

**Source:** `SE2026_Topic-List-and-Teams.xlsx` → sheet **Topic List**, row 19 (columns A–N).
**Team Assignment Reference:** sheet **Approved Teams**, rows 28–31, updated 2026-10-12.

| Field | Original Value (Translated from Course Sheet) |
|---|---|
| **No.** | 14 |
| **Topic Code** | AI-03 |
| **Domain** | AI |
| **Topic Name** | GitHub Project Coach for student teams |
| **Problem / Objective** | Tool that reads issue/PR/commit metadata of authorized repositories and generates progress reports and collaboration risks, without automated individual grading. |
| **Mandatory MVP** | GitHub OAuth/App; dashboard; stale issue/PR detection; contribution map; weekly summary; explainable rules. |
| **Suggested Tech** | GitHub API; Node/Python; PostgreSQL; optional LLM summary |
| **Difficulty** | Advanced |
| **Max Teams** | 1 |
| **Team Size** | 3–5 students |
| **Mandatory GitHub Evidence** | API mocks; rule tests; rate-limit handling; audit log; privacy statement. |
| **Confirmed Teams** | 1 |
| **Remaining Slots** | 0 |
| **Status** | Closed |

**Team Assignment:**

| Student ID | Full Name | Team ID | Team Name | Role | Topic Code | Assignment Result |
|---|---|---|---|---|---|---|
| 23001819 | Hoang Khanh An | SE2026-T07 | Entropy | Member | AI-03 | Choice 1 |
| 23001829 | Truong The Anh | SE2026-T07 | Entropy | Member | AI-03 | Choice 1 |
| 23001851 | Ban Khanh Duy | SE2026-T07 | Entropy | Member | AI-03 | Choice 1 |
| 23001857 | Do Minh Duyen | SE2026-T07 | Entropy | Team Lead | AI-03 | Choice 1 |

> **Administrative note (confirmed with instructor — 2026-12-26):** the **GitHub repository** column in the original sheet listed `https://github.com/duyendojhs/SE2026-15-1`; the repository was renamed to `https://github.com/duyendojhs/SE2026-T07` (GitHub permanently redirects `SE2026-15-1` to `SE2026-T07`) and confirmed with the instructor as the official submission repository.

---

## 2. What the Product Is and Who It Serves

### 2.1 Problem Statement

Student teams building course projects on GitHub commonly face:

- Not knowing which PRs are sitting idle or which issues have been forgotten.
- Not noticing when code reviews concentrate on one or two teammates.
- Having no data-backed progress report and relying only on gut feeling.
- Merging AI-assisted code without anyone on the team understanding it well enough for the oral defense.
- Having no verifiable proof that a tracking tool does not read or store source code.

This product reads **metadata** from GitHub repositories authorized by the team, computes team metrics, detects workflow bottlenecks, explains findings with evidence links, and recommends concrete team actions. It **never reads or stores source code**; text fields such as commit messages or bodies are **processed transiently in memory only** to derive metadata and never persisted. It **never scores** or **ranks individual members**.

### 2.2 One-Line Positioning

> **GitHub Project Coach gives student teams visibility into progress, collaboration risks, and review coverage — including AI-assisted code — without turning teammates into surveillance subjects.**

### 2.3 Target Users

| Role | Need | Permissions |
|---|---|---|
| **Team Lead** | Install the GitHub App, administer workspace settings, monitor team health | Administration: install App, manage settings, delete workspace data. **Sees zero additional personal data compared to a member** |
| **Member** | Track team flow, shared warnings, and symmetric contribution map | View dashboard, findings, and symmetric contribution map; grant/withdraw consent and purge own personal data |
| **Auditor / Instructor** (not a regular product user) | Verify the system stores zero source code | Read-only access to the Transparency view if given a link |

Instructors are **not product users**. There is no instructor dashboard, no grading score, and no leaderboard.

### 2.4 Non-Goals

- Not an individual grading, scoring, or member evaluation tool.
- Not an instructor surveillance dashboard.
- Not a Kanban board, task assignment tool, or internal chat app.
- Not an AI plagiarism detector for disciplinary action.
- Never stores diffs, patches, blobs, file contents, or issue/PR/comment bodies; text fields are processed transiently in memory only to extract derived metadata.

---

## 3. Target Capabilities

### 3.1 Mandatory MVP

| # | Capability | Required Outcome | Limits / Notes |
|---|---|---|---|
| 1 | **GitHub OAuth/App** | Users sign in, install the App on repositories, and the backend stores the installation **after verifying `installation_id` belongs to the user** | No PATs; no long-lived token fallback |
| 2 | **Metadata Ingestion** | Backfill 90+ days of issue/PR/review/commit metadata + receive live events via webhooks | Never store file content, patch, diff, or body; body/commit message processed transiently only to derive metadata |
| 3 | **Team-Level Metrics** | Cycle time, review latency, WIP, stale counts, review concentration, throughput | Always display sample size `n`; label small samples `"Weak signal"` |
| 4 | **Progress Report** | Issues closed/opened per week, PRs merged per week, milestone completion % | If repo uses no milestones: report throughput only and note absence. Milestone forecast is **Should**, not mandatory MVP |
| 5 | **Stale Issue/PR Detection** | Detect inactive issues/PRs with evidence links | Must filter PRs out of the `/issues` endpoint to prevent double counting |
| 6 | **Contribution Map** | Member × activity-type matrix: PRs opened, reviews, issues closed, commits (commit column toggleable/hideable) | Symmetric for all members; no scores, no rankings, no composite totals |
| 7 | **Explainable Rules** | YAML rules with ID, version, severity, evidence, confidence, and recommended action | Every finding includes a falsification condition ("what would prove this conclusion wrong") |
| 8 | **Dashboard** | 4 primary KPIs: PRs awaiting review, stale issues, milestone completion %, review concentration; plus top 3 recommended actions and finding links | p95 <= 1.5 s warm cache; <= 3 s cold |
| 9 | **Weekly Summary** | 3–5 bullet points, every numeric claim cited; zero fabricated numbers | Claim-bound validator; deterministic template fallback on LLM error |
| 10 | **Audit + Privacy Statement** | Verifiable audit log hash chain; public `/privacy` page stating what is read, not read, retention periods, and AI flag scope | Canonical digest; checkpoint anchored outside DB |
| 11 | **Rate-Limit Handling** | Read rate-limit headers, backoff, respect `Retry-After`, never crash on 403/429 | Offline tests with 403/429 fixtures |

### 3.2 Progress Report — Mandatory Topic Requirement

The topic explicitly requires generating a progress report. Flow metrics (cycle time, WIP) alone do not answer "how much of our planned work is done." Therefore the product also provides:

| Metric | Definition | Presentation |
|---|---|---|
| `issues_closed_per_week` | Issues closed per week | Absolute count + `n`; 4-week comparison |
| `issues_opened_per_week` | Issues opened per week | Absolute count displayed alongside closed count |
| `prs_merged_per_week` | PRs merged per week | Absolute count + `n` |
| `milestone_completion` | Closed issues / total issues in milestone | Percentage + `"x/y issues"`; hidden if empty |
| `milestone_forecast` (**Should**) | Milestone completion forecast (beyond MVP) | P50–P80 percentile range, never a single promised date |
| `scope_change` | Issues added to or removed from milestone during the week | Absolute count; warning on large changes |

**Milestone forecast method (Should, outside MVP):** 1,000-trial Monte Carlo simulation over weekly closed-issue throughput, returning a P50–P80 range and probability of finishing before the deadline. With fewer than 6 weeks of data, display `"Weak signal"` and do not promise a specific date. The **mandatory** progress report requires only the count metrics above.

### 3.3 Product Differentiators

The three capabilities below are not novel ML algorithms, but differentiate the product from GitHub Insights, `actions/stale`, Swarmia, and RepoSense in **target audience, explainability, and ethical guardrails**.

**Priority:** A, B, and C are **Should** items, outside mandatory MVP. Mandatory MVP passes without A/B/C. B is Should because it depends on GitHub returning file paths without patches. C is Should because mandatory progress reporting needs only counts. The AI flag in A is enabled only under unanimous member consent (c).

#### A. Review Depth — Detecting Rubber-Stamp Reviews

**Problem:** As PRs grow larger and use AI assistance, reviews easily become rubber-stamps: fast approvals, zero comments, nobody genuinely reading the change.

**Signals (100% metadata):**

- PR size: `additions + deletions`, `changed_files`.
- Elapsed time from PR open to first approval.
- Review comment / submission counts from `GET /pulls/{n}` (`review_comments`, `comments`, `changed_files`); **no need to fetch** `/pulls/{n}/comments`, so comment text is never read.
- **Self-declared** AI tool markers: bot-agent author, branch prefix (`copilot/`, `claude/`, etc.), or `Co-authored-by` commit trailer. At **commit level**, store only boolean `commit.ai_coauthored`. At **PR level**, store `pr.ai_signal` (boolean) and `pr.ai_signal_reason` (`bot` / `branch_prefix` / `trailer`). Never store raw trailers or commit bodies.
- Never reads source code; never runs an AI-code classifier.

**Bot rules:**

- Per-person metrics and contribution map: **exclude bot accounts** (`type == "Bot"`, login ending with `[bot]`).
- Review depth: **retain PRs opened by bot agents** and annotate the AI signal; bots never appear in individual metrics or contribution maps.

**Output:** Team-level finding. The "rubber-stamp review" rule **runs independently of the AI flag**: any large PR approved too quickly with zero comments triggers the finding. The AI flag is purely an **optional annotation**. Example: *"3/5 PRs over 400 lines were approved in under 5 minutes with 0 review comments; 2 of them carry self-declared AI assistance markers."* Suggested actions: split smaller PRs, pair-review, or apply a checklist on high-risk PRs.

**Mandatory UI disclosures:**

- Only detects self-declared AI markers; disabled trailers or copy-pasted chatbot code are **invisible** to the system.
- **Not** an AI cheating detector and never used for academic discipline or grading.
- Default thresholds: PR **>= 400 lines**, approved in **< 5 minutes**, **0 review comments**. Thresholds are configurable; always labeled as an advisory signal, not a verdict.
- Workspaces can **disable the AI flag**; the fast-review rule **continues running** without AI annotations. Disabling Review Depth findings requires turning off the rule separately.

#### B. Defense Readiness Map

**Problem:** Code gets merged without teammates understanding it well enough for the oral project defense, especially AI-assisted changes.

**Approach:** Module × member coverage matrix showing who has **authored** or **reviewed** each module, derived strictly from file path metadata (GraphQL fetches only `path`, `additions`, `deletions`; never `patch`). Rendered **symmetrically** for all members with zero scores or rankings.

**Output:** Team-level finding, e.g., *"Module `audit/` has only 1 contributor; 2 AI-annotated PRs in this module lack peer review."* Suggested action: pair-review before the oral defense.

**Limits:**

- If file paths are unavailable without patches, degrade gracefully to `"unclassified module"` without fetching patches.
- Never used to claim an individual "knows nothing"; strictly a review-coverage map.

#### C. Milestone Forecast

**Problem:** Teams cannot tell whether they are on track to finish a milestone on time.

**Approach:** Monte Carlo simulation over historical weekly closed-issue throughput; outputs probability intervals rather than a single promised date.

**Limits:** Small sample sizes produce wide intervals; always display `n` and `"Weak signal"`; never used to evaluate individuals.

### 3.4 Optional Extensions

The following items are **outside** the mandatory topic MVP and are implemented only without compromising MVP stability.

| Extension | Value | Precondition |
|---|---|---|
| Working Agreements | Teams define shared workflow targets (review SLA, WIP limit) | Stable dashboard |
| Intervention Ledger | Log coaching actions and measure before/after impact | Sufficient before/after window |
| Weekly Pulse (3 questions) | Capture perceived team health | Aggregate `n >= 3`; separate opt-in consent |
| Collaboration Graph | Visualize who reviews whom and single-touch modules | File path metadata; suppress centrality when `N < 6` |
| Simulator | Simulate "what if peer reviews happen within 24h" | Sufficient historical data |
| 65-Team Synthetic Benchmark (56 archetypes + 9 edge/borderline) | Measure rule precision/recall | Human-designed ground truth |
| Markdown/PDF Export | Share team reports | Never export raw personal data |
| Repo Replay | Replay 8-week project timeline | Metadata-only, zero code reads |
| Facts Q&A | Cited Q&A over computed facts | LLM restricted to allowlisted fact tools |

---

## 4. Infrastructure

### 4.1 High-Level Diagram

```text
Users (Team Lead / Member)
        |
        v
+------------------------------+
| Frontend: Next.js            |
| dashboard, findings, map     |
+--------------+---------------+
               | REST
               v
+------------------------------+
| Backend: FastAPI (Python)    |
| api / auth / ingestion       |
| metrics / contributions      |
| rules / ai / audit           |
+-------+--------------+-------+
        |              |
        v              v
+--------------+  +--------------+
| PostgreSQL   |  | Redis + ARQ  |
| metadata,    |  | queue, cache |
| findings,    |  +--------------+
| audit        |
+--------------+
        ^
        | GitHub App: REST/GraphQL + webhook
        | LLM API (optional, with mock/template fallback)
```

### 4.2 Components

| Component | Technology | Responsibility |
|---|---|---|
| **Frontend** | Next.js | Dashboard, findings, contribution map, readiness map, weekly summary, transparency |
| **Backend** | FastAPI, Python | REST API, business logic, rule engine, metric computation |
| **Database** | PostgreSQL 16 | Store filtered metadata, metrics, findings, audit log, consents |
| **Queue / Cache** | Redis + ARQ | Asynchronous webhook processing, dashboard caching |
| **GitHub** | GitHub App, REST/GraphQL, webhooks | Metadata source; least-privilege scopes; no PAT |
| **LLM** | External API or mock/template | Narrates pre-computed facts only; never computes numbers |
| **Deploy** | Docker Compose (local/sandbox), Coolify + GHCR (production) | Reproducible local demo and production deployment |
| **CI** | GitHub Actions | Tests, linting, typechecks, build, privacy & security scans |

### 4.3 Infrastructure Principles

- **Single modular monolith backend**, no microservices.
- **Multi-tenant** scoped by `tenant_id`; one workspace per team.
- **Zero source code stored**; PostgreSQL holds filtered metadata only.
- Redis is **not** primary storage; queue and cache only.
- LLM is **optional**; full functionality works offline with deterministic templates/mocks.
- Audit checkpoints are **anchored outside the database** to detect full-chain tampering.

---

## 5. Data Storage Policy

### 5.1 Stored in PostgreSQL

Every business record carries a mandatory `tenant_id`:

| Data Group | Stored | Never Stored |
|---|---|---|
| Repo / Installation | ID, repo name, sync state | Long-lived tokens, PATs |
| Issue | ID, number, title, state, assignees, labels, timestamps | `body`, issue description text |
| Pull Request | ID, number, title, state, size, base/head SHA, timestamps | `body`, `patch`, `diff` |
| Review | Review state, timestamp, reviewer login | Review comment text, `diff_hunk` |
| Comment | `body_length`, `has_code_block` | Comment body text |
| Commit | SHA, timestamp, `message_subject` (first line), `ai_coauthored` (boolean) | Full commit message, trailer text, diff |
| Pull Request — AI Flag | `ai_signal` (boolean), `ai_signal_reason` (`bot` / `branch_prefix` / `trailer`) | Content used to infer AI authorship |
| File Path (if available) | `path`, `additions`, `deletions` | File content, `patch` |
| Metrics / Findings | Computed figures, evidence links, rule metadata, confidence, priority | Raw personal profiles |
| Audit Log | SHA-256 hash chain, pseudonymous `actor_hash` | Raw login or email in audit entries |
| Consent | Version, timestamp, scope | Free-text consent notes containing extra PII |

### 5.2 Forbidden Storage List

`patch`, `diff`, `blob`, `file_content`, `raw_content`, `body`, `body_html`, `body_text`, `comment_body`, `commit_body`, `diff_hunk`, `commit.message` (as a stored column), `respondent_key` (in API responses).

**Enforcement:** `strip_payload()` runs before database writes and before logging. Commit messages and issue/PR/comment bodies are inspected **transiently in memory** solely to derive `message_subject`, `body_length`, `has_code_block`, `commit.ai_coauthored`, and `pr.ai_signal`, then discarded immediately. This transient processing is disclosed explicitly in `PRIVACY.md`.

### 5.3 Retention Periods

| Data Type | Retention |
|---|---|
| Raw webhook events | 30 days |
| Issue/PR/review/commit metadata | 1 year |
| Metrics, findings, summaries | 1 year |
| Audit logs | 1 year, archived + external checkpoint; never selectively deleted |
| Pulse responses | 90 days, aggregate only |
| Personal data upon withdrawal request | Purged/anonymized within 24 hours; recorded in audit log |

### 5.4 Tenant Isolation

- All business queries filter strictly by `tenant_id`.
- Tenant context is resolved from authenticated session + URL; client-supplied `tenant_id` is never trusted.
- Mandatory isolation test: two tenants, two repos, two findings — Tenant A can never access Tenant B's data.

---

## 6. Training and Testing Data

### 6.1 Model Training: None

The product performs **zero model training** and **zero fine-tuning**.

- The rule engine executes deterministic YAML rules.
- Collaboration graphs use classic graph algorithms.
- The simulator runs discrete-event simulation, not machine learning.
- Optional LLM calls invoke an external API over allowlisted facts with zero weight updates.

### 6.2 Required Test Datasets

| Dataset | Purpose | Minimum Scale | Authored By |
|---|---|---|---|
| GitHub Mock JSON Fixtures | Offline deterministic tests without network calls | One fixture per endpoint/edge case | Team |
| Privacy Adversarial Fixtures | Prove `patch`/`body`/`diff_hunk` are stripped | Payloads containing `patch`, `body`, `diff_hunk`, PR-in-issues | Team |
| Synthetic Teams (Extension) | Measure rule precision/recall | 65 teams (56 archetypes + 9 edge/borderline) with ground truth | Human-authored labels (never self-labeled by AI) |
| LLM Evaluation Cases | Verify citations, refusal on missing facts, zero fabricated numbers | 20 eval cases | Team |
| Live `SE2026-T07` Repo History (Extension) | Field study on real team metadata | 150-day repository history | Team |

> **Note:** Synthetic data is used strictly for **regression testing**, never training. Ground-truth labels must be designed by humans; AI-generated labels over AI-generated inputs would invalidate precision/recall measurements.

---

## 7. AI Role and Guardrails

### 7.1 Narrow Narration Scope Only

AI **never** computes metrics, triggers rules, ranks findings, draws graphs, or runs simulations. AI acts strictly as an optional natural-language narration layer.

| AI Does | AI Never Does |
|---|---|
| Write weekly summaries from allowlisted facts JSON | Compute numbers or query GitHub directly |
| Explain findings in plain language | Grade, rank, or evaluate individuals |
| Summarize team actions from deterministic findings | Create, edit, or close GitHub issues/PRs |
| Format/translate summaries | Read source code, diffs, or unfiltered comment bodies |
| Answer facts-only Q&A (extension) | Answer when required facts are missing |

### 7.2 AI Modules and Controls

| Component | Role |
|---|---|
| `ai/prompt.py` | Builds prompts strictly from vetted facts |
| `ai/grounding.py` / `ai/validator.py` | Verifies every numeric claim matches cited facts and blocks personal names, abusive wording, or burnout/emotion inference |
| `ai/citation.py` / `ai/validator.py` | Enforces `[F#]` citations per factual claim |
| `ai/mock.py` | Deterministic mock provider for offline testing |
| `ai/fallback.py` | Deterministic template fallback whenever the LLM is disabled or fails |

**Guardrails:**

- Missing facts → refuse generation and return explicit `refusals`.
- Every factual claim requires a valid `[F#]` citation.
- Never mention individual logins in a negative context.
- Never infer emotion, stress, or burnout.
- Untrusted titles are wrapped in delimiters and truncated to 200 characters.
- Hard token cap, daily budget cap, and 20 s timeout.
- Any provider or validator failure falls back cleanly to the deterministic template.

### 7.3 Training Requirement

None. No internal models, no fine-tuning, and no trained embeddings. When enabled, only filtered facts JSON is transmitted.

### 7.4 Backend Module List

`api`, `auth`, `github`, `ingestion`, `metrics`, `contributions`, `rules`, `graph`, `coaching`, `pulse`, `simulator`, `ai`, `audit`, `exports`.

`contributions` is mandatory for MVP; `graph`, `coaching`, `pulse`, `simulator`, and `exports` are extensions.

---

## 8. User-Facing Outputs

| Output | Contents | Visible To |
|---|---|---|
| **Dashboard** | 4 primary KPIs (PRs awaiting review, stale issues, milestone completion %, review concentration), top 3 recommended actions, milestone progress | All members |
| **Findings** | Severity, confidence, evidence links, rule ID/version, falsification condition | All members |
| **Contribution Map** | Member × activity matrix: PRs opened, reviews, issues closed, commits | All members at identical granularity |
| **Progress Report** | Issues closed/opened, PRs merged, milestone %; milestone forecast is **Should** | All members |
| **Readiness Map** | Module × member authoring/review coverage; single-touch defense gaps | All members |
| **Weekly Summary** | 3–5 cited bullet points | All members |
| **Transparency** | What is read/not read, live audit hash-chain verification | All members; auditor with link |
| **Export** (extension) | Cited Markdown report | All members |

### 8.1 Contribution Map — 4 Fixed Columns

| Column | Source | Notes |
|---|---|---|
| PRs Opened | Pull requests authored by member | Raw count |
| Reviews | Review submissions by member | Excludes comment bodies |
| Issues Closed | Issues closed by member | Raw count |
| Commits | Commits on default branch | **Toggleable / hideable** when unreliable |

**Commit column limitations (disclosed on UI):**

- Counts commits on the **default branch** only; unmerged feature-branch commits are excluded.
- Squash merges collapse commit counts and distort volume.
- Commits with unlinked author emails cannot be attributed to a GitHub login.

When any of these conditions significantly affects accuracy, the UI allows hiding or automatically warns on the Commit column. Commit counts are never used for ranking.

### 8.2 Contribution Map Display Principles

- **Symmetric:** every member sees the exact same data at the exact same granularity.
- **No scores, no rankings, no composite totals.**
- Sorted alphabetically by login, never by activity volume.
- No private team-lead view of individual metrics.
- Findings remain team/module-scoped; the contribution map is descriptive only, never a finding source.

---

## 9. Ethics, Privacy, and Consent Boundaries

### 9.1 Non-Negotiable Invariants

- No individual findings, scores, or rankings.
- No instructor dashboard, grading, or leaderboards.
- Never store source code, diffs, patches, blobs, bodies, or `diff_hunk`; bodies/commit messages are processed transiently in memory only and never written to DB or logs.
- Never use Weekly Pulse data to identify dissatisfied individuals.
- Never auto-post messages, auto-open issues, or auto-assign work on GitHub.
- Strict multi-tenant isolation across workspaces.

### 9.2 Consent and Withdrawal

- Each member explicitly opts in to: (a) activity metadata ingestion, (b) symmetric contribution map visibility, (c) AI signal flagging (`pr.ai_signal`) and team-level Review Depth annotations, and (d) pseudonymous weekly pulse.
- Consent records store policy version, timestamp, and scope; never opt-in by default.
- **AI flagging activates only with unanimous consent (c).** If even one member has not consented or withdraws, workspace AI flagging turns off automatically while the fast-review rule continues running without AI annotations.
- Members may withdraw consent at any time: personal data is purged/anonymized within 24 hours, contribution map rows are removed, and workspace AI flags are cleared until unanimous consent is restored.
- Consent withdrawal never breaks team-level dashboards.

### 9.3 AI Detection Boundaries

Review Depth is **not** an AI cheating detector. It recognizes only self-declared metadata markers (bot agents, branch prefixes, commit trailers) and must never be used for academic discipline or grading. Because AI markers are sensitive in academic settings, `PRIVACY.md` explicitly discloses their existence, visibility, unanimous-consent requirement, and non-disciplinary scope. Finding titles stay team-scoped and never name individuals.

### 9.4 Legal Reference Framework

References Vietnam's Law on Personal Data Protection No. 91/2025/QH15 and Decree 356/2025/ND-CP (effective 2026-01-01), covering rights to be informed, consent, access, correction, and deletion. Teams must verify current statutory texts at deployment time; **this section is not legal advice**.

---

## 10. Product Acceptance Criteria

The product satisfies its requirements when supported by the following evidence:

| # | Criterion | Verification Evidence |
|---|---|---|
| 1 | Install App and ingest `SE2026-T07` | Live App installation or walkthrough + mocks; >= 90 days metadata |
| 2 | Dashboard answers the 3 core questions from facts | Overview displays 4 primary KPIs + top 3 prioritized actions with evidence links, verified by API tests, frontend unit tests, and Playwright E2E/a11y *(an ad-hoc 5-tester / 30 s usability survey was not part of the original topic requirements and was formally descoped)* |
| 3 | Offline deterministic rules with tests | Rule unit suite: positive trigger, negative non-trigger, edge cases, determinism |
| 4 | Explainable findings | Rule ID/version, metrics, evidence links, and falsification condition |
| 5 | Symmetric contribution map | Member × 3–4 activity matrix (commit column hideable); zero scores/ranks; opt-in consent |
| 6 | Progress report | Weekly issues opened/closed, PRs merged, milestone completion % |
| 7 | Cited weekly summary | 20 eval cases; executed at least once against a real model; validator + deterministic template fallback (`LLM_ENABLED=false` default) |
| 8 | Provable privacy | Automated tests verifying zero `patch`, `diff`, `body`, or `diff_hunk` in DB or logs |
| 9 | Verifiable audit log | Tampering/deleting any entry fails verification; external checkpoint mismatch fails verification |
| 10 | Safe rate-limit handling | Offline tests for 403/429 backoff, `Retry-After`, and non-retry on 401/404 |
| 11 | Complete API mocks | Fixtures covering issues, PRs, reviews, commits, webhooks, PR-in-issues, bodies, and `diff_hunk` |
| 12 | Public privacy statement | Public `/privacy` route matching `PRIVACY.md` byte-for-byte, covering consent/withdrawal and AI flag scope |
| 13 | Review depth (**Should**) | 500-line PR approved in 3 min with 0 comments and **no AI marker** still triggers finding; adding an AI trailer adds the AI annotation; same-size PR with 4 comments does not trigger |
| 14 | Readiness map (**Should**) | 3 modules × 4 members fixture; single-author unreviewed module triggers finding; symmetric score-free map |
| 15 | Disable AI flag | Missing consent (c) or workspace toggle off clears `pr.ai_signal`; fast-review rule **still runs** without AI annotation; metrics and contribution map stay operational |

**Statistical conventions:** always show sample size `n`; use order-statistic medians when `n >= 6`; label `n < 6` as `"Weak signal"` with no 95% CI; treat unmerged PRs as censored rather than cycle time = 0.

---

## 11. Risks and Limitations

| Risk | Impact | Mitigation |
|---|---|---|
| Small team size (3–5 students) | Noisy metrics, misleading percentages | Always show `n`, `"Weak signal"` badge, avoid over-claiming on small samples |
| Incomplete self-declared AI markers | Review depth misses unannotated AI code | Disclose limitation on UI; never use for discipline |
| `/commits` reflects default branch only | Skewed commit counts and lead times | Disclose limitation; allow hiding Commit column; map commits via PRs |
| Squash / rebase merges | Distorted commit counts | Never rank by commits; associate commits with PRs |
| Missing file paths | Readiness map / module graph unavailable | Degrade gracefully; never fetch patches to compensate |
| LLM number hallucination | Loss of trust | Claim-bound validator + `[F#]` citations + deterministic template fallback + 20-case eval |
| Review bottleneck | Fast AI coding outpaces human review | Encourage smaller PRs and pair reviews; never skip review |
| Cross-tenant data leak | Severe privacy breach | Mandatory `tenant_id` scoping + 2-tenant isolation tests |
| Payload `body` leaking into logs | Violates Zero-Code Retention | `strip_payload()` before DB and logging + adversarial tests |
| Arbitrary default rule thresholds | False positives | Transparent thresholds, working agreements, acknowledgement flow, 65-team synthetic benchmark |

---

## 12. Related Products and Differentiation

| Product | What It Does | Key Difference |
|---|---|---|
| **GitHub Insights / Contributors** | Activity charts and contribution pulse | No explainable coaching rules, milestone progress reports, or defense readiness map |
| **actions/stale** | Auto-labels inactive issues/PRs | Single-purpose bot; no team dashboard or explainable findings |
| **Swarmia** | Enterprise working agreements, review SLAs, analytics | Built for commercial engineering management, not student self-coaching |
| **LinearB / Jellyfish** | Enterprise engineering productivity dashboards | Management-focused, large org datasets, not metadata-only for small student teams |
| **RepoSense / AutoVCS** | Tracks student contributions for instructor grading | Built for instructors to grade; our product serves the team itself and prohibits grading |
| **AI Code Review Bots** | Reads source code to review PRs | Reads code; our product stores zero code and coaches workflow health |

**Core Differentiators:**

1. **Audience:** Built for student teams to self-coach, never for instructor surveillance or enterprise management.
2. **Data:** Strictly metadata-only with automated tests proving zero code/body persistence.
3. **Explainability:** Every finding ships with its rule, metrics, evidence links, and falsification condition.
4. **Ethics:** Zero individual scores or rankings, symmetric contribution maps, explicit opt-in consent and 24h purge.
5. **AI-Assisted Code Readiness:** Review depth + defense readiness map tailored specifically to student project workflows.

---

## 13. Common Defense Q&A

| Question | Concise Answer |
|---|---|
| "How does this differ from GitHub Insights?" | Insights shows raw counts; Project Coach adds explainable YAML rules, milestone progress & forecasts, defense readiness maps, and verifiable privacy/audit chains. |
| "How does this differ from Swarmia?" | Swarmia targets commercial engineering management; Project Coach targets student teams with zero-code retention and strict anti-grading guardrails. |
| "Where is AI used?" | AI only narrates pre-computed facts with citations; all metrics and rule rankings are 100% deterministic code. |
| "Does it detect AI-written code?" | Only self-declared metadata markers (bot authors, branch prefixes, commit trailers); never used as a plagiarism detector or for discipline. |
| "Does it store source code?" | No. Allowlisted metadata only, backed by adversarial tests verifying `patch`/`body`/`diff_hunk` are stripped before persistence and logging. |
| "Do you train any models?" | No training or fine-tuning; optional LLM calls invoke an external API over vetted facts with a deterministic template fallback. |
| "Why not score individual members?" | Explicitly prohibited by the topic brief and harmful to team dynamics; the contribution map is symmetric and score-free. |
| "What if a team has very little data?" | Always displays sample size `n` and `"Weak signal"` badges, omits 95% CIs below `n = 6`, and makes no causal claims. |

---

## Appendix A — Glossary

| Term | Definition |
|---|---|
| Metadata | Activity descriptors (IDs, states, timestamps, line counts, author logins) excluding source code and text bodies |
| Finding | A team- or module-scoped workflow issue detected by a deterministic rule with evidence and severity |
| Contribution Map | Symmetric member × activity table displaying raw counts with zero scores or rankings |
| Readiness Map | Module × member authoring/review matrix highlighting single-touch bus-factor gaps before defense |
| Review Depth | Advisory signal for large PRs approved quickly with zero review comments, optionally annotated with self-declared AI markers |
| Zero-Code Retention | Architectural guarantee that source code, diffs, patches, blobs, and bodies are never persisted |
| Tenant | A team workspace strictly isolated by `tenant_id` |
| Ground Truth | Human-authored expected labels used to measure rule precision and recall on synthetic teams |

## Appendix B — Relationship to Other Documents

| Document | Role |
|---|---|
| [`docs/01-requirements/product-brief.md`](product-brief.md) | This document: product scope, goals, ethical boundaries, and acceptance criteria |
| [`docs/traceability.md`](../traceability.md) | Requirements-to-implementation and test evidence traceability matrix |
| [`docs/BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) | Technical contract: invariants, architecture decisions, and acceptance checks |
| [`PRIVACY.md`](../../PRIVACY.md) | Public repository privacy policy |
| [`docs/adr/`](../adr/) | Architecture Decision Records (`15/15` Accepted) |
| [`docs/HANDOFF.md`](../HANDOFF.md) | Handoff status, ratified decisions, and operational state |

> **Final Principle:** Read metadata only, never source code; never score or rank individuals; back every finding with evidence and state explicitly whenever data is weak.
