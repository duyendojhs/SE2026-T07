# Use Cases — GitHub Project Coach (SE2026-T07)

**Status:** use-case specification for the SRS. Backend modules and the workspace frontend pages are delivered; live external steps (real install, funded LLM) remain as noted per UC.
**Related:** [`product-brief.md`](product-brief.md) · [`mvp-acceptance.md`](mvp-acceptance.md) · [`../02-architecture/architecture.md`](../02-architecture/architecture.md) · [`../adr/ADR-009-no-individual-score.md`](../adr/ADR-009-no-individual-score.md)

## 1. Actors

| Actor | Description |
|---|---|
| Team lead | Installs the GitHub App, administers the workspace; sees no extra personal data |
| Member | Views dashboard/finding/contribution map; manages own consent |
| GitHub App / GitHub API | Metadata source + webhook; never grants code content |
| LLM provider (optional) | Narrates audited facts only; a mock can replace it |

## 2. Use Case Diagram

```mermaid
flowchart LR
  LEAD([Team lead])
  MEM([Member])
  GH([GitHub App / API])
  LLM([LLM provider - optional])
  subgraph COACH[GitHub Project Coach]
    UC1([UC-01 OAuth login])
    UC2([UC-02 Install App, select repo])
    UC3([UC-03 Sync metadata])
    UC4([UC-04 View dashboard & findings])
    UC5([UC-05 View contribution map])
    UC6([UC-06 View progress report])
    UC7([UC-07 View weekly summary])
    UC8([UC-08 Manage / withdraw consent])
    UC9([UC-09 Verify audit])
    UC10([UC-10 Ask questions about facts])
  end
  MEM --- UC1
  LEAD --- UC1
  LEAD --- UC2
  GH --- UC2
  GH --- UC3
  MEM --- UC4
  MEM --- UC5
  UC5 -. "symmetric for every member" .-> MEM
  MEM --- UC6
  MEM --- UC7
  LLM -. "receives filtered facts only" .-> UC7
  MEM --- UC8
  LEAD --- UC8
  MEM --- UC9
  LEAD --- UC9
  MEM --- UC10
  UC10 -. "fixed allowlisted facts + citations" .-> LLM
  UC3 --> UC4
```

## 3. Use case list

| ID | Name | Actor | FR | Status |
|---|---|---|---|---|
| UC-01 | GitHub OAuth login | Lead, Member | FR-01 | Done (S1) |
| UC-02 | Install GitHub App, select repo | Lead | FR-02 | Done — OAuth login + installation `175162542` synced `duyendojhs/SE2026-T07`; fresh install flow waits for GitHub sudo confirmation |
| UC-03 | Sync metadata (backfill + webhook) | System / Lead on demand | FR-03, FR-04, FR-05 | Done (S1) |
| UC-04 | View dashboard and findings | Member, Lead | FR-08, FR-09 | Done — API + `/`, `/findings`, `/findings/[id]` |
| UC-05 | View contribution map | Member, Lead | FR-16 | Done — API + `/contribution-map` (consent-gated rows) |
| UC-06 | View progress report | Member, Lead | FR-24 | Done — API + `/progress` |
| UC-07 | View weekly summary | Member, Lead | FR-10 | Done — API + `/weekly-summary` (template path default; OpenRouter free-model eval passed, LLM opt-in via `LLM_ENABLED=true`) |
| UC-08 | Manage / withdraw consent | Member | FR-11 | Done — API + `/settings/consents` (grant, withdrawal notices, viewer read-only) |
| UC-09 | Verify audit and transparency | Lead, Member | FR-19 | Done — `/audit/verify` + `/transparency` |
| UC-10 | Ask questions about facts | Member, Lead | FR-21 | Implemented as a Stretch endpoint; only fixed metric and active-findings lookups, with citations and refusal when data is missing |

## 4. Core use cases

### UC-02 — Install GitHub App and select repo

- **Precondition:** user is OAuth-logged in (UC-01).
- **Main flow:** lead installs the App on a repo → GitHub redirects to the setup URL with `installation_id` → the system calls `GET /user/installations` with the **user's** token and stores the installation **only if it belongs to that user** → repo is attached to the tenant → authorized repos are listed.
- **Alternative:** `installation_id` on the URL does not belong to the user (forged) → reject with `403`/`400`, create no tenant/repo. No GitHub App credential configured → sync returns `503`; **never fall back to a PAT**.
- **Postcondition:** repo exists in the workspace with `sync_status = pending`; no fabricated data.

### UC-03 — Sync metadata

- **Main flow:** 90-day backfill (configurable `BACKFILL_DAYS`, resumable cursor) through the rate-limited GitHub client → `strip_payload()` removes forbidden fields **before DB and before logs** → normalizer stores issues/PRs/reviews/commits; objects carrying `pull_request` never enter the issues table → webhooks processed asynchronously, deduped by `delivery_id` (PK `processed_deliveries`), `202` returned immediately.
- **Alternative:** wrong `X-Hub-Signature-256` → `401`, no processing. Duplicate delivery → processed once. 403/429 → backoff/`Retry-After`. Payloads with `patch`/`diff`/`body`/`diff_hunk` → keys dropped; `body_length`/`has_code_block` and `message_subject` (≤ 200 chars) computed **before** stripping.
- **Postcondition:** DB holds filtered metadata only; cursor and `last_synced_at` updated; audit records the operation.

### UC-04 — View dashboard and findings

- **Precondition:** repo synced (UC-03).
- **Main flow:** open dashboard → 4 KPIs (PRs awaiting review, stale issues, milestone %, review concentration), progress chart, top-3 actions → open a finding → inspect `rule_id`/`rule_version`, evidence links, confidence, and the "what would falsify this" note → acknowledge when handled.
- **Alternative:** insufficient data → "not enough data" empty state, never fake zeroes; small `n` → "weak signal" label.
- **Bound:** findings stay at team/module level; titles never name a person (ADR-009).

### UC-05 — Contribution map

- **Main flow:** open the map → person x activity matrix (PRs opened, reviews, issues closed, commits); any two members see **the same data at the same depth**; no lead-only view. Closed issues are attributed to the recorded closer (`closed_by_login`), with the legacy assignee list as fallback.
- **Alternative:** commit column hidden with a note when data is unreliable (default-branch-only, squash merges, email mismatch); a member who withdrew consent disappears from the map.
- **Postcondition:** no total score, no ranking, no sorting by total activity.

### UC-06 — Progress report

- **Main flow:** issues closed/opened per week, PRs merged per week, milestone completion as "x/y issues", `scope_change` warnings.
- **Alternative:** repo without milestones → throughput only, stated explicitly; empty milestone → percentage hidden, never divide by zero.

### UC-07 — Weekly summary

- **Main flow:** the system builds a facts JSON from metrics/findings → LLM (or mock) narrates 3–5 bullets; **every sentence containing a number must carry a citation**, checked by the validator against the facts.
- **Alternative:** missing facts → refusal, no summary generated; LLM failure → fixed template fallback; a number that does not match facts → draft rejected.

### UC-08 — Manage / withdraw consent

- **Main flow:** member reviews current consent scope (metadata ingestion, symmetric map display, AI flag) → withdraws part or all → personal data deleted/anonymized within 24h, recorded in audit.
- **Alternative:** consent (c) missing from any member → workspace disables the AI flag automatically; the team dashboard keeps working.

### UC-09 — Verify audit

- **Main flow:** open Transparency/audit → `GET /tenants/{slug}/audit/verify` walks the hash chain; edited/deleted entry → verification fails; external checkpoint mismatch → fails.
- **Bound:** audit holds `actor_hash` (pseudonymous) only — no login or email.

### UC-10 — Ask questions about facts (Stretch)

- **Precondition:** user is authenticated in the tenant workspace.
- **Main flow:** submit a question → a deterministic resolver selects one fixed team-metric or active-findings lookup → the lookup derives facts using the authenticated tenant ID → the response cites each answer fact.
- **Alternative:** unsupported question or missing metric observations → refuse without calling the provider; invalid/provider-failed output → deterministic cited template.
- **Bound:** no arbitrary SQL, caller-supplied field/path dispatch, comment content, finding titles/descriptions/evidence, source code, or person-level data is provided to the provider. The resolver never forwards the raw question to the provider.
- **Allowlist:** `cycle_time_hours`, `prs_awaiting_review`, `throughput_per_week`, `wip_count`, `stale_pr_count`, `stale_issue_count`, and active team/module findings only.
- **Evidence:** `backend/tests/test_qa_api.py` covers citation grounding, missing-data refusal, tenant/role boundaries, and adversarial question/finding-title content.
