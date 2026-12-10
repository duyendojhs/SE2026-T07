# Field Study — Running the Coach on Its Own Repository (SE2026-T07)

**Status:** descriptive field-study report, snapshot 2026-12-10. Aggregate-only by design (ADR-009): no per-person metrics, scores, or rankings appear anywhere in this report.
**Related:** [`01-requirements/product-brief.md`](01-requirements/product-brief.md) · [`traceability.md`](traceability.md) · issue #76
**Rule:** English only on GitHub (`.ai/AGENTS.md` §3).

## 1. Purpose and method

Source of truth for this study is the product itself, run live against `duyendojhs/SE2026-T07`:

- GitHub App installed on the repository (installation verified via App JWT during #36).
- Metadata backfilled through the product's own sync endpoint (90-day window, metadata only — no code, diffs, patches, or bodies stored).
- Final snapshot after a fresh re-sync on 2026-12-10: status `ready`, zero sync errors.
- Statistics below are aggregates computed from the product's local database tables (issues, pull_requests, pr_files, pr_reviews, comments, commits). No per-person breakdowns were computed or are reported.

## 2. Snapshot

| Table | Rows |
|---|---|
| issues | 57 |
| pull_requests | 42 (30 merged, 12 unmerged/censored) |
| pr_files | 379 |
| pr_reviews | 34 |
| comments | 54 |
| commits | 28 (default-branch list endpoint) |

Data window: earliest stored activity 2026-10-13 → snapshot 2026-12-10 = **8.3 weeks**. Activity is heavily concentrated: 24 of 30 merges and 53 of 57 issue creations fall in the final week (2026-12-07 week). The preceding six weeks show near-zero merged throughput in the stored data.

## 3. Gate evaluation (D-14 / D-15)

| Gate | Rule | Observed | Verdict |
|---|---|---|---|
| Data volume | Fallback if < 4 weeks of data **or** < 3 merged PRs | 8.3 weeks, 30 merged PRs | Quantitative **descriptive** statistics allowed |
| Interventions | Pre/post or ITS only with recorded interventions | 0 agreements, 0 interventions recorded | Effect evaluation **not applicable** |
| Causal claims | Never from this design | N=1 team, builders are the subjects | **No causal claims** in this report |

## 4. Descriptive results (aggregate only)

- **Cycle time (merged PRs):** median ≈ 0.0 h, p75 = 0.4 h; 26 of 30 merged PRs completed in under 1 hour. Interpretation: this measures the same-session burst pattern of the final week (author, review, and merge within minutes), not a steady-state flow. Unmerged PRs (12) are censored, never counted as 0.
- **Review latency:** median first-review ≈ 0.0 h over 32 PRs with reviews — same burst caveat; reviews happened in the same working session as creation.
- **Review concentration:** HHI = 0.839 over 34 counted reviews from only 2 distinct reviewer accounts. Concentration is high, but with two reviewers the index is structurally high; the meaningful signal is "the reviewer pool is two accounts", not the decimal.
- **WIP / staleness now:** 6 open PRs, 0 stale (>14 days untouched) open PRs, 0 stale open issues at snapshot.
- **Throughput (merged/week):** Oct 19: 3 · Oct 26–Nov 30: 0 each · Dec 7: 24.
- **Issues opened/closed (last 4 weeks):** only the final week is non-zero (opened 53, closed 25) — this reflects the Sprint-2 issue breakdown created on 2026-12-10, not organic issue flow.

## 5. Not measurable from current ingestion (honest gaps)

- **PR size:** `additions + deletions = 0` for all 30 merged PRs. The pulls **list** endpoint used by backfill omits these fields (they exist only on the single-PR GET / GraphQL). Median PR size is therefore reported as *not measurable* until ingestion fetches per-PR size (follow-up alongside #62 readiness work).
- **Milestone completion:** milestone membership is not stored on issues, so completion percentages cannot be computed from local data (GitHub milestones exist; ingestion change required).
- **Effect of interventions:** zero agreements/interventions recorded in the study window (the coaching API shipped at the end of it), so the effect endpoint has nothing to evaluate yet.

## 6. Limitations

- **N=1, reflexivity:** the team studied is the team that built the tool; expectations and session behaviour (same-session approve/merge) dominate the cycle-time distribution.
- **Hawthorne / deadline confounders:** activity spikes in the final pre-deadline week; the Oct 26–Nov 30 gap is a schedule gap, not a tool effect.
- **Burst dominance:** 80% of merges happen in one week. Medians describe that burst, not long-run flow. Any trend claim would be unfounded.
- **Metadata-only by design:** file paths exist (`pr_files`, 379 rows) but code content was never read; readiness conclusions are limited to coverage counts.

## 7. Qualitative part — status

Team interviews and pulse responses are **not** part of this snapshot and are not fabricated here. They remain the planned qualitative work:

- Semi-structured interviews with all four members (what the dashboard changed, if anything).
- At least one recorded agreement + one intervention cycle in the next sprint so the effect endpoint (#66) can be exercised on real data.

## 8. Follow-ups generated by this study

1. Fetch per-PR `additions`/`deletions` (single-PR GET or GraphQL fields) so PR-size and Review-depth rules have real inputs.
2. Store issue milestone membership at ingestion to make completion measurable.
3. Record the first agreement + intervention pair and re-run this report after the Sprint-4a window.

> Bottom line: the system ingests its own repository end-to-end (live App, sync, audit chain verified), and the honest finding is that **the team's real pattern — long silence, then a same-session burst — is exactly what the metrics must not over-interpret**. That is the design lesson this study was for.
