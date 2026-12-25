# MVP Acceptance — GitHub Project Coach (SE2026-T07)

**Status:** acceptance criteria for the mandatory MVP, with the Should group tracked separately. Values the assignment does not set are marked **TBD** — never invented.
**Related:** [`product-brief.md`](product-brief.md) · [`use-cases.md`](use-cases.md) · [`../BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) · [`../traceability.md`](../traceability.md)

## 1. Done means

One build running in Docker Compose, with the GitHub App installed for real (or video + mocks when no credential exists), satisfying all 11 capabilities in §6 of [`product-brief.md`](product-brief.md), with the evidence in §2 below. Mocks do not replace the live-install evidence in criterion 1.

**Delivery note (2026-12-26):** the workspace web pages are present for every criterion that names one (`/`, `/progress`, `/findings`, `/findings/[id]`, `/contribution-map`, `/weekly-summary`, `/settings/consents`, `/transparency`, `/privacy`), and closed-issue counts are attributed to the recorded closer. Criterion 1 live sync is confirmed for installation `175162542` on `duyendojhs/SE2026-T07` (`sync_status=ready`, 150-day live window in [`../field-study.md`](../field-study.md)); criterion 2 is verified via automated API, frontend unit, and Playwright E2E/accessibility tests showing the 4 KPIs and top 3 actions directly from grounded facts (the self-imposed 5-tester / 30 s study was not required by the course assignment and has been descoped); criterion 7 has a passing real-model run (OpenRouter free model, 20/20, faithfulness/citation/refusal 1.000) and the LLM remains opt-in via `LLM_ENABLED=true` with template fallback.

## 2. Criteria and evidence

| # | Criterion | Verifiable evidence | FR |
|---|---|---|---|
| 1 | App installed, T07 repo ingested | Real install or video + mock; 90 days metadata (configurable) | FR-02, FR-03 |
| 2 | Dashboard answers the 3 core questions from facts | Overview `/` displays PRs awaiting review, stale issues, milestone completion, review concentration, and top 3 priority actions; verified by automated API, frontend unit, and Playwright E2E/a11y tests *(optional 5-tester/30 s human study descoped — not required by the assignment)* | FR-09 |
| 3 | Rules run offline with tests | Rule test suite: match → finding, no-match → no finding, edge cases | FR-07, FR-13 |
| 4 | Findings are explainable | `rule_id`, `rule_version`, evidence link, confidence, falsification condition | FR-08 |
| 5 | Contribution map is symmetric | Person x opened-PR/review/closed-issue/commit matrix (commit column may hide); no score/rank; consent enforced | FR-16 |
| 6 | Progress report exists | Issues closed/opened per week, PRs merged per week, % milestone (hidden when empty) | FR-24 |
| 7 | Weekly summary is cited | 20 eval cases; at least one real-model run; below threshold → LLM off, template only; validator + fallback | FR-10, FR-11 |
| 8 | Privacy is provable | Tests: no `patch`, `diff`, `body`, `diff_hunk` in DB/logs | FR-11, FR-13 |
| 9 | Audit verifies | Edit/delete an entry → verify fails; external checkpoint mismatch → fails | FR-11, FR-19 |
| 10 | Rate limiting is safe | Tests for 403/429, `Retry-After`, no retry on 401/404 | FR-12 |
| 11 | API mocks are complete | Fixtures: issue, PR, review, commit, webhook, PR-in-issues, body, `diff_hunk` | FR-13 |
| 12 | Privacy statement is public | `PRIVACY.md` + `/privacy` page + consent/withdrawal + AI-flag disclosure | FR-11 |

## 3. Should group (does not block MVP)

| # | Criterion | Evidence |
|---|---|---|
| 13 | Review depth | Fixture: 500-line PR, approved after 3 min, 0 comments, **no AI signal** → finding still created (rule independent of flag); add AI trailer → finding annotated; same size with 4 comments → no finding |
| 14 | Readiness map | Fixture: 3 modules x 4 members; single-touch, unreviewed module with an AI-flagged PR → module-level finding; map symmetric, score-free |
| 15 | AI flag off | Missing consent (c) or workspace flag off → no `pr.ai_signal`; fast-review rule still runs without annotation; metrics and map unaffected |

## 4. Metric display rules (all criteria)

- Always show `n` next to a metric. n < 6: "weak signal" only (no median CI). Median CI only at n ≥ 6.
- Unmerged PRs are censored. Cycle time is never 0 for them.
- Every metric carries `as_of` and reproduces from the same data + `as_of`.
- Insufficient data → "not enough data" empty state. Never a fake zero.

## 5. Open questions (TBD, decide before the stated sprint)

| Question | Decide by |
|---|---|
| Correct-answer threshold for the dashboard test (criterion 2) | Descoped (2026-12-26): the course assignment does not require a 5-tester timed human study; Overview dashboard clarity and accessibility are verified via automated frontend + Playwright E2E/axe checks |
| LLM eval thresholds (faithfulness/citation targets) | Decided in code/config: faithfulness and citation ≥ 0.95, refusal = 1.0; live 20-case eval passed 20/20 on 2026-12-17 against OpenRouter free model (see `docs/04-quality/llm-eval-results.md`), LLM remains opt-in via `LLM_ENABLED=true` with template fallback |
| Room/label retention job (raw 30 days, aggregates 1 year) — exists in contract; execution sprint | S4a |
| Table names `repositories`/`pr_reviews` in code vs `repos`/`reviews` in contract | Keep code; mapping documented in data-model |
