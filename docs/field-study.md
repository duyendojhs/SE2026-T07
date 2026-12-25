# Field Study — Running the Coach on Its Own Repository (SE2026-T07)

**Status:** descriptive 150-day live field-study report, snapshot `2026-12-24` / `2026-12-25` (prospective post-intervention window active). Aggregate-only by design (ADR-009): no per-person metrics, scores, rankings, logins, or respondent keys appear anywhere in this report.
**Related:** [`01-requirements/product-brief.md`](01-requirements/product-brief.md) · [`traceability.md`](traceability.md) · [`04-quality/human-eval-results.md`](04-quality/human-eval-results.md) · issues `#76`, `#270`
**Rule:** English only on GitHub (`.ai/AGENTS.md` §3).

## 1. Purpose and method

Source of truth for this study is the deployed product itself, run live against `duyendojhs/SE2026-T07` on tenant `duyendojhs-175162542` (`Asia/Ho_Chi_Minh`):

- GitHub App installed on the repository (metadata-only — no code, diffs, patches, or issue/PR bodies stored).
- Full-semester sync configured with `BACKFILL_DAYS=150` (~21.4 weeks) and `SYNC_COOLDOWN_SECONDS=300`.
- Snapshot read directly from production PostgreSQL using strictly read-only aggregate `SELECT` queries after the `2026-12-24T16:57:22Z` sync (`sync_status=ready`, zero sync errors).
- Audit trail verified by row counts only: **1,704** `audit_logs` entries anchored by **2** `audit_checkpoints`.
- No per-person breakdowns, GitHub logins, or pulse respondent keys were queried or reported.

## 2. Snapshot (`2026-12-24`, `BACKFILL_DAYS=150`)

| Table | Rows (2026-12-10 baseline) | Rows (2026-12-24 live) | Notes |
|---|---:|---:|---|
| `issues` | 57 | **113** | 109 closed, 4 open; **108** with `closed_by_login` closer attribution; **98** linked across **6** milestones |
| `pull_requests` | 42 (30 merged) | **185** | **154** merged, 3 open, 28 closed unmerged (censored) |
| `pr_files` | 379 | **1,387** | File path + churn metadata only |
| `pr_reviews` | 34 | **210** | Across **4** distinct reviewer accounts |
| `comments` | 54 | **520** | Metadata only (length, code-block flag) |
| `commits` | 28 | **673** | Default-branch metadata |
| `audit_logs` | — | **1,704** | Anchored by **2** `audit_checkpoints` |

Data window: earliest stored activity `2026-10-13` → latest activity `2026-12-24` = **10.3 weeks** (72 days) inside the configured 150-day backfill window.

## 3. Gate evaluation (D-14 / D-15)

| Gate | Rule | Observed (2026-12-24) | Verdict |
|---|---|---|---|
| Data volume | Fallback if < 4 weeks of data **or** < 3 merged PRs | 10.3 weeks, 154 merged PRs | Quantitative **descriptive** statistics allowed |
| Interventions | Pre/post or ITS only after post-intervention window accrues | 1 active Working Agreement (`active_from=2026-12-25`), 1 prospective Intervention (`planned_at=2026-12-24T17:15:00Z`) | **Prospective only** — 21-day window started `2026-12-25`; no measured post-effect claimed yet |
| Causal claims | Never from this design | N=1 team, builders are the subjects | **No causal claims** in this report |

## 4. Descriptive results (aggregate only)

- **Cycle time (154 merged PRs):** median **0.58 h**, p75 **2.53 h**; **99 of 154** (64.3%) merged in under 1 hour. Closed unmerged PRs (28) and open PRs (3) are censored, never counted as 0.
- **PR size (churn):** **153 of 154** merged PRs have non-zero `additions + deletions` (fixing the Dec 10 gap). Median churn is **358.0** lines (`additions + deletions`).
- **Review latency:** median first-review **0.26 h**, p75 **1.38 h** over **154** reviewed PRs.
- **Review concentration:** HHI = **0.349** over **210** attributed reviews across **4** distinct reviewer accounts (down from `0.839` across 2 accounts on Dec 10).
- **WIP / staleness at snapshot:** **3** open PRs, **0** stale (>14 days untouched) open PRs, **0** stale open issues.
- **Throughput (merged PRs/week):** Oct 12: **3** · Oct 19: **3** · Oct 26–Nov 30: **0** each · Dec 7: **60** · Dec 14: **21** · Dec 21: **67**.
- **Issues opened (by creation-week cohort, closed count as of snapshot):** Oct 12: 4 opened (4 closed) · Dec 7: 60 opened (59 closed) · Dec 14: 10 opened (10 closed) · Dec 21: 39 opened (36 closed).
- **Open findings at snapshot (17 total):**
  - `review_too_fast`: **15** (`open`)
  - `module_coverage_risk`: **1** (`open`)
  - `wip_limit`: **1** (`open`)

## 5. Coaching clock & Weekly Pulse (aggregate only)

### Active Working Agreement
- **Name:** `Review PRs within 24 hours`
- **Rule metric:** `review_latency_hours <= 24`
- **Window:** `active_from = 2026-12-25`, `active_to = null`

### Prospective Intervention
- **Action:** `Add all 4 collaborators to CODEOWNERS and rotate PR reviews within 24h`
- **Planned at:** `2026-12-24T17:15:00Z`
- **Expected effect:** Reduce median PR cycle time and unblock cross-review merges
- **Measurement status:** `measured_at = null`, `actual_effect = null`. The 21-day post-intervention window started on `2026-12-25` and is still accruing — **do not treat this as a measured pre/post effect yet**.

### Weekly Pulse (`week_start = 2026-12-21`, `n = 4`)
Aggregate averages only (no individual responses or respondent keys accessed):

| Week | Respondents (`n`) | Satisfaction (1–5) | Learning (1–5) | Support (1–5) |
|---|---:|---:|---:|---:|
| `2026-12-21` | 4 | **4.00** | **3.75** | **4.25** |

## 6. Previously unmeasurable gaps — status

- **PR size:** **Resolved.** Per-PR `additions + deletions` is now populated for **153 / 154** merged PRs (median 358.0 lines).
- **Milestone completion:** **Resolved.** **98 / 113** issues carry milestone membership across **6** distinct milestones.
- **Closer attribution:** **Resolved.** **108 / 113** issues carry `closed_by_login` metadata (FR-28).
- **Effect of interventions:** **Still pending.** First Working Agreement and Intervention are now recorded; post-intervention measurement requires completing the 21-day window starting `2026-12-25`.

## 7. Limitations (`D-14` / `D-15`)

- **N=1, reflexivity:** the team studied is the team that built the tool; expectations and same-session workflows strongly shape cycle time and review latency.
- **Hawthorne / deadline confounders:** 148 of 154 merges (96.1%) fall in the final three weeks (Dec 7–Dec 24). The Oct 26–Nov 30 gap reflects course schedule cadence, not a tool effect.
- **Burst dominance:** short median review latency (`0.26 h`) explains why `review_too_fast` dominates open findings (15 / 17).
- **Metadata-only by design:** file paths exist (`pr_files`, 1,387 rows) but code content was never read; readiness conclusions remain limited to coverage counts.
- **Single-week pulse baseline:** `n = 4` covers one week (`2026-12-21`) and cannot establish a longitudinal trend.

## 8. Qualitative team feedback (4 members)

Team responses are collected separately and **not fabricated here**. Each member's entry remains pending until submitted:

| Member | Feedback status |
|---|---|
| Member 1 | Pending team responses |
| Member 2 | Pending team responses |
| Member 3 | Pending team responses |
| Member 4 | Pending team responses |

## 9. Follow-ups generated by this study

1. Export 20–30 blinded, PII-free historical snapshots using `scripts/eval/export_blind_snapshots.py`, complete independent labeling (`@Hatou1`, `@AnHoang15`), and score agreement with `scripts/eval/cohens_kappa.py` in [`04-quality/human-eval-results.md`](04-quality/human-eval-results.md).
2. Re-run the aggregate snapshot after the 21-day post-intervention window (on or after `2027-01-15`) to record `measured_at` and `actual_effect`.
3. Collect and append the 4-member qualitative responses above without inventing quotes.

> Bottom line: the system now ingests 10.3 weeks of real history inside a 150-day window (`154` merged PRs, `1,387` PR files, `673` commits, `210` reviews, `1,704` audit entries) with PR size, milestones, closer attribution, an active Working Agreement, a prospective Intervention, and a 4/4 Weekly Pulse baseline — while honestly deferring both causal claims and post-intervention effect measurement until the 21-day window completes.
