# ADR-007 — Discrete-event simulation for team-level review scenarios

- **Status:** Proposed — pending team review; not accepted.
- **Date:** 2026-12-11
- **Deciders:** SE2026-T07 — Entropy (approval required before implementation)
- **Related:** BUILD-CONTRACT D-16, I-01…I-14; FR-17 (Could); Issues [#73](https://github.com/duyendojhs/SE2026-T07/issues/73), [#72](https://github.com/duyendojhs/SE2026-T07/issues/72); [field-study snapshot](../field-study.md); ADR-001, ADR-002, ADR-003, ADR-005, ADR-009, ADR-010, ADR-011, ADR-013.

## Context

Issue #73 asks the team to lock the simulator method and limits before implementation. Issue #72 calls for a discrete-event counterfactual around a first review within 24 hours, using historical metadata, with MAPE, interval reporting, caveats, and synthetic known-outcome validation. BUILD-CONTRACT D-16 is binding:

> Simulator is a discrete-event simulation, not ML prediction; backtest at weeks 7–9 only pre-intervention. With S3 intervention: holdout fit 1–4, predict 5–6, or synthetic. Report MAPE + CI + caveat.

The full Implementation Guide v2.0 is unavailable. This ADR uses the current repository contract and explicitly lists unresolved details instead of supplying requirements from the missing guide.

### Available observations

The current schema stores tenant and repository IDs; PR creation, current state, current draft flag, merge and close timestamps; and review submission timestamps and states. The existing `review_latency_hours` metric is creation-to-first-human-review. Cycle time uses creation-to-merge and excludes unmerged PRs as censored. Throughput uses merged PRs; WIP is an as-of count of open non-draft PRs.

The schema does not store historical review-ready/draft transitions, review-request timestamps, reviewer availability or capacity, working hours, reviewer effort, code complexity, or causal reasons for delay. A `submitted_at` timestamp describes a submitted review event; it does not reveal the full review process or active effort. Any use of PR creation as a review-ready proxy is a proposed assumption, not an observed fact.

### Field-study evidence and limits

The 2026-12-10 descriptive snapshot records 57 issues, 42 PRs (30 merged, 12 unmerged/censored), 34 reviews, and 8.3 weeks of stored activity. Twenty-four of 30 merges and 53 of 57 issue creations occurred in the final week. Median cycle time was approximately 0.0 hours (p75 0.4 hours); median first-review latency was approximately 0.0 hours among 32 PRs with reviews. No agreements or interventions were recorded.

Although the snapshot passes the contract's field-study volume fallback (at least four weeks and three merged PRs), it is not representative temporal coverage for stable calibration: the preceding six weeks had near-zero merged throughput, followed by a deadline-associated burst. Sufficient total rows do not repair sparse weekly coverage. Near-zero same-session latency does not mean review requires no effort. With no recorded intervention, no intervention effect can be evaluated. Treat this as a dated, N=1 descriptive snapshot; do not interpret the burst as steady-state behavior or causal evidence. Prefer synthetic backtesting until a later review establishes eligible history.

## Decision

Use a small, deterministic, team-level discrete-event simulator for the Issue #72 review-within-24-hours scenario. This is a conditional scenario analysis, not ML prediction, a promise about future throughput, or an estimate of actual causal impact.

The simulator consumes an immutable, tenant-scoped set of already-ingested metadata facts. It does not call GitHub, read code, or inspect comment bodies. It is separate from the rule engine and AI narration. Metrics and event transitions are computed by deterministic code; any later narrative may only describe those computed facts under ADR-005.

### Considered alternatives

| Alternative | Benefits | Limits | Decision |
|---|---|---|---|
| Static analytical estimates from average historical review delay | Simple, inexpensive, easy to explain | Averages hide censoring and burst timing; cannot represent event ordering, window boundaries, or scenario timelines | Not selected as the FR-17 model |
| Supervised ML prediction of cycle time or throughput | Can fit complex relationships if representative labelled history exists | Conflicts with D-16; current history is small and non-stationary; invites unsupported predictive/causal claims; less transparent and requires separate validation | Rejected |
| Discrete-event simulation (DES) | Makes arrivals, reviews, terminal events, time windows, assumptions, and matched scenarios explicit; reproducible on synthetic histories | Accuracy depends on inputs and assumptions; the minimal model has no observed reviewer-capacity queue | Selected, subject to this ADR's gates |

DES is not inherently accurate and does not remove modelling assumptions. It is selected because the contract requires it and it exposes those assumptions for review.

## Model boundary and architecture

- One tenant/workspace at a time; outputs are repository/team aggregates only.
- Inputs are filtered PR lifecycle metadata and submitted review metadata already available to the application. Cross-tenant data is never pooled.
- No source code, file contents, patches, diffs, full commit messages, comment bodies, or person-level performance features.
- The simulator has no direct database or GitHub client dependency. A later extraction/service boundary supplies validated facts; calibration, event execution, backtest metrics, and serialization remain separable deterministic functions inside the modular monolith (ADR-001).
- Reuse current metric definitions where applicable. Keep FR-17 separate from `backend/app/metrics/forecast.py`, which implements FR-27 milestone completion by resampling weekly issue closures. Do not replace or duplicate that function.
- A standard-library min-heap event queue (`heapq`) is sufficient for the proposed single-process, single-workspace model. A new simulation dependency such as SimPy is not justified until implementation evidence demonstrates a need.
- Proposed input metadata: explicit observation/cohort window; tenant/repository-scoped PR arrival, current draft/state, merge/close timestamps; human review submission timestamps and states; chosen calibration mode; simulator version; and explicit random seed.
- Proposed output: aggregate baseline and scenario metrics, metric units/windows/sample counts, censored/excluded counts, calibration source/window, seed and repetition count, assumptions, and interval labels. Do not serialize per-PR traces, member identities, or cross-tenant aggregates.

These are architecture boundaries, not a new API, persistence schema, database migration, or runtime configuration.

## Event model and state

### Clock, queue, and window

Use UTC instants. The simulation clock advances to the next event in a min-heap. Each event is ordered by `(timestamp, precedence, insertion_sequence)`; the sequence makes equal-time ordering deterministic. Proposed precedence is: PR arrival, submitted first review, merge/close terminal event, then window end. This lets a review and merge at the same instant count as a review before termination. Duplicate source events are deduplicated by their already-available event identity before scheduling.

The event window is half-open `[start, end)`. Events exactly at `end` are outside the observed window; unresolved PRs are censored at that boundary. Inputs before `start`, after `end`, with missing required timestamps, or with impossible ordering (for example, merge before creation) are excluded with reason counts, never repaired by inventing events. Normalize timezone-aware timestamps to UTC. Reject or separately report naive timestamps; do not silently assume a local timezone.

### Events and state transitions

| Event | Meaning and evidence |
|---|---|
| `PR_ARRIVAL` | PR enters the cohort at stored `created_at`. |
| `REVIEW_READY` | Conceptual point at which the review-delay clock starts. No historical timestamp is stored today; see the proposed proxy and open decision below. |
| `FIRST_REVIEW_SUBMITTED` | First non-bot review with a valid `submitted_at` and a submitted state. It is an observed review submission, not proof that all review work is complete. |
| `PR_MERGED` | Terminal event at stored `merged_at`. |
| `PR_CLOSED_UNMERGED` | Terminal event at stored `closed_at` without a merge; retain as unmerged/censored for cycle time. |
| `WINDOW_END` | Stops processing at the declared horizon; unresolved PRs remain right-censored. |

Initial PR state comes only from available metadata. Do not synthesize missing reviews, readiness transitions, reviewer assignments, or merge events. Reviews after a terminal PR event do not count as the first review for that PR. PRs with no qualifying review by their observable follow-up horizon are censored for review latency; they are not assigned zero latency.

**Proposed clock-start assumption:** use `created_at` as a proxy for review-ready time only for an eligible PR whose stored `is_draft` is false. State explicitly that draft history is unavailable: a currently non-draft PR may have been draft earlier, and a currently draft PR may have a different lifecycle than its latest flag reveals. Exclude records currently marked draft from the primary analysis and report their count; do not claim this recovers historical readiness. This assumption requires reviewer agreement before Issue #72.

### Baseline and 24-hour policy scenarios

- **Baseline:** replay the eligible arrival and observed first-review-delay behaviour from the calibration data. For the minimal model, sample empirical inter-arrival gaps and review delays; preserve cohort/week context when enough data supports it. If the history cannot support a defensible distribution, use synthetic validation and label the historical scenario unavailable.
- **Review-policy scenario:** hold the arrival process and all other assumptions constant; set the simulated first-review delay to `min(sampled baseline delay, 24 elapsed hours)`. This models a hypothetical guarantee that eligible PRs receive a first submitted human review no later than 24 elapsed hours. It is not a claim that a team can deliver the guarantee or that it changes productivity.
- **Qualifying review (proposed):** first submitted, non-bot PR review with a valid `submitted_at`, regardless of whether its state is approval, changes requested, or comment. Pending/non-submitted reviews do not qualify. The repository does not currently document a narrower Issue #72 definition; reviewer agreement is required.
- **Time convention (proposed):** 24 hours means elapsed UTC hours, not business hours. No business calendar or team work schedule is stored.
- **Draft handling (proposed):** exclude PRs whose current stored flag is draft from the primary cohort and report them separately. Historical draft-to-ready time is not inferable.
- **Merge behaviour:** preserve the empirical post-first-review-to-merge delay for eligible merged PRs in both scenarios; do not turn a review into a merge. Where no post-review merge delay is observed, keep the merge outcome unknown/censored. This conditional assumption needs review because the data cannot identify how a changed review policy would affect later work.
- **Capacity:** do not model reviewer queues or resource contention. No reliable capacity/availability metadata exists. The independent empirical delay samples can understate interactions during arrival bursts; outputs must say so.
- **Randomness:** use matched random streams/common random numbers for baseline and policy runs so each pair shares arrivals and other sampled inputs. Report the seed and repetitions to make scenario differences reproducible.

The output is a conditional team-level scenario estimate. It cannot establish that reducing review delay improves cycle time, throughput, learning, productivity, or team wellbeing.

## Calibration protocol

Calibration is permitted only when a reviewer-approved observation window and eligible pre-intervention history exist.

1. Select one tenant/repository and a chronological observation window before examining evaluation results. Keep tenant isolation and the original timestamps.
2. Include PRs created in the selected arrival cohort. Exclude bots from human-review latency. Exclude current drafts from the primary cohort under the proposed rule above; count exclusions. Do not deduplicate distinct PRs based on title or content.
3. Use empirical inter-arrival gaps and empirical first-review delays rather than fitting a parametric or ML model. Keep weekly grouping when needed to expose non-stationarity; do not smooth away zero-activity weeks or the final-week burst.
4. Estimate post-review-to-merge delay only from eligible PRs with an observed first review and merge. Treat unmerged/closed records as censored for cycle time, not zero. Right-censor no-review PRs at the last valid observation time. Do not treat missing timestamps as zero, impute a timestamp, or count them as a completed event.
5. Reject invalid or negative durations. Exclude reviews submitted after the PR's terminal event from the review-delay sample. Record every exclusion reason and denominator.
6. A historical calibration is **inadequate** when valid timestamps cannot establish chronological order; arrival or review observations lack a declared denominator/window; the evaluation horizon has insufficient follow-up; the cohort is dominated by a one-off burst or a schedule gap; intervention status is unknown; or the resulting distribution is too sparse to report meaningful sample counts and sensitivity. These are data-quality conditions, not newly mandated numeric cutoffs.
7. BUILD-CONTRACT D-14's `<4 weeks OR <3 merged PRs` is a field-study fallback, not a simulator-calibration threshold. No repository-mandated minimum sample size for simulator calibration is defined. A numeric simulator-specific threshold must be agreed in review before Issue #72; it must not be inferred from D-14 or the FR-27 forecast's six-week weak-signal rule.
8. Record the calibration mode (historical or synthetic), eligible PR/review counts, censored/missing counts, window, intervention status, and seed. Do not silently refit after looking at the holdout.

The 2026-12-10 field-study snapshot is burst-dominated and contains no recorded intervention; it is insufficient evidence for a stable historical counterfactual calibration. Synthetic backtesting is the preferred validation path unless new eligible history is separately reviewed.

## Backtesting protocol

Backtests are chronological. Never randomly split PRs or weeks, leak future events into calibration, calibrate on the evaluation period, or use post-intervention data to fit a pre-intervention baseline.

### Case A — Adequate pre-intervention history, no intervention in the backtest window

Preserve D-16's rule: evaluate weeks 7–9 only when those weeks are pre-intervention. D-16 does not specify the fitting window for this case; that missing detail is unresolved and must be approved before implementation. Until then, do not claim a contract-compliant historical error result for this case.

### Case B — An S3 intervention exists

Preserve the specified split exactly: fit weeks 1–4, evaluate/predict weeks 5–6, or use synthetic history. Fit only the permitted pre-intervention period. Before a real run, reviewers must confirm the weeks 5–6 evaluation window is not being used to fit the model and how it relates to intervention timing. If intervention timing makes the holdout ineligible or ambiguous, use synthetic history rather than moving the split or using post-intervention data to fit the baseline.

### Case C — Sparse, burst-dominated, or unreliable history

Use synthetic histories with known generated outcomes. A synthetic pass validates event mechanics and metric calculations only; it does not validate field calibration, future accuracy, intervention effect, or external validity.

### MAPE, error counts, and zero denominators

For a selected metric, compute `MAPE = mean(|forecast - observed| / |observed|) × 100` over valid evaluation observations with a non-zero observed denominator. Report valid count and excluded-zero count. Never divide by zero or replace a zero with an arbitrary epsilon. Near-zero non-zero values remain mathematically valid but can dominate percentage error; flag them, publish absolute-error metrics in the metric's units, and provide sensitivity summaries. If all observed denominators are zero, report MAPE as unavailable, not zero.

Do not tune assumptions after inspecting holdout results without recording the change and using a new untouched evaluation window. No simulator error pass threshold exists in the current contract.

## Metrics and uncertainty

Reuse product definitions where they apply; report values at a declared team/repository scope and observation window.

| Metric | Unit and aggregation | Count / censoring / missing policy |
|---|---|---|
| PR throughput | Merged PRs per calendar week, counted by `merged_at` | `n` is merged PR count; windows with zero merges remain explicit zero observations for absolute error and are excluded from MAPE denominator. |
| Median review latency | Elapsed hours from the proposed review-ready start (creation-time proxy until readiness is observable) to first qualifying submitted human review | `n` is PRs with valid first-review timestamps. No-review PRs are right-censored at follow-up end and reported separately; missing/invalid timestamps are excluded with counts. |
| Median cycle time | Hours from `created_at` to `merged_at`, consistent with current metric | `n` is completed merged PRs. Unmerged or not-yet-merged PRs are censored per I-14; never zero. |
| WIP | Open, non-draft PR count at each declared as-of instant, consistent with current metric | Report as an as-of count, with draft count separate; do not treat it as a completed-flow measure. |
| Reviewed within 24 hours | Eligible PRs with first qualifying review at or before 24 elapsed hours divided by eligible PRs with a complete 24-hour observation opportunity | Count PRs censored before the 24-hour follow-up separately; count a no-review PR as not meeting the target only when the full 24-hour opportunity is observed. |

Every result reports the time window, unit, sample count, censored/missing/excluded counts, calibration mode, and limitations. Reuse existing metric semantics rather than silently changing product definitions.

### Repetitions and intervals

- Require an explicit seed and record it with the simulator version and inputs. Pair baseline and policy runs with common random numbers.
- **Proposed initial policy:** 1,000 paired replications, matching the existing FR-27 forecast's default run count; make the count explicit and configurable. This is a proposal for review, not a repository requirement.
- Report the empirical 2.5th and 97.5th percentiles as a proposed 95% **simulation interval**, conditional on the calibrated input distributions and model assumptions. It describes simulated outcome variability; it is not a confidence interval for a population effect.
- Report the paired scenario difference distribution separately. A narrow interval can still omit calibration error, non-stationarity, omitted reviewer capacity, or model misspecification.
- Calibration uncertainty is distinct. If enough independent chronological blocks exist, a separately labelled block-bootstrap over eligible weeks may refit empirical inputs and rerun the simulation; report those quantiles as a bootstrap-based calibration/simulation uncertainty interval. Do not call it a confidence interval for causal effect. If the available history cannot support the resampling design, report calibration uncertainty as not estimated.
- Monte Carlo variability can be assessed by repeated fixed-seed batches or convergence checks; do not present it as historical sampling uncertainty. All interval methods and counts must be stated with results.

## Synthetic validation plan

All simulator tests use locally generated metadata and standard-library/in-process facilities only; no external GitHub calls. Exact mechanics cases and stochastic aggregate cases are distinct.

| Scenario | Expected check | Validation class |
|---|---|---|
| Fixed arrivals and constant review/merge delays | Reproduce hand-calculated event times and team metrics exactly | Deterministic mechanics |
| All eligible baseline reviews already within 24 hours | Policy produces no review-delay change under matched inputs | Scenario invariant |
| Delays above 24 hours | Policy first-review events occur at the 24-hour cap; merge remains a separate later event | Deterministic mechanics |
| Zero arrivals | Empty aggregate with `n=0`; MAPE unavailable when no valid observations | Edge/metric handling |
| Missing review timestamp | Exclusion/censoring is explicit; no fabricated review | Data quality |
| Unmerged/closed without merge | Censored cycle time; no zero duration | Censoring |
| Event exactly at window end | Excluded by half-open window and counted as boundary/censored | Boundary |
| Simultaneous arrival, review, and merge events | Stable precedence and insertion sequence produce repeatable state | Ordering |
| Fixed seed, repeated execution | Identical event aggregates and serialized result | Determinism |
| Two tenants with overlapping synthetic IDs | Each run reads and returns only its selected tenant aggregate | Isolation |
| Forbidden source/body sentinels in deliberately adversarial input | Input validator/allowlist rejects or strips prohibited fields before simulation | Privacy |

**Proposed synthetic acceptance tolerance:** deterministic hand-calculated fixtures require exact equality (zero numerical tolerance, except documented floating-point representation at serialization). Seeded stochastic fixtures must reproduce exactly for the same seed and inputs; where the test checks a generated distribution against its known parameter, use a predeclared statistical interval and report repetitions rather than an invented MAPE pass threshold. The exact stochastic acceptance rule must be approved before Issue #72 because the repository does not define one. These tests do not replace the separate 60-team FR-18 benchmark in Issue #74.

## Privacy, security, and interpretation

The following are invariants, not optional modelling choices:

- Tenant isolation for every read, calculation, cache key, and output; no cross-tenant aggregates.
- Metadata-only input. Never fetch, persist, or analyze raw source code, file contents, patches, diffs, comment bodies, or full commit messages. Keep `message_subject` only if an existing authorized upstream feature requires it; the simulator does not need it.
- No individual score, ranking, productivity estimate, reviewer-effort estimate, or person-level output. Do not expose reviewer identities in simulation results.
- No unsupported causal claims. The policy scenario is not a randomized experiment and must not be described as an observed intervention effect.
- No LLM-generated ground truth. Synthetic outcomes are authored deterministically by tests/fixtures.
- Offline tests only; no external GitHub requests.
- Keep the result team-level and hypothetical. State N=1 field-study limitations, same-session/deadline/exam confounding, Hawthorne/reflexivity effects, historical observation bias, limited external validity, and omitted reviewer capacity.
- Do not claim shorter review delay necessarily increases actual throughput, productivity, learning, or wellbeing.

## Consequences

### Positive

- Event order, censorship, assumptions, evaluation periods, and output uncertainty are inspectable and reproducible.
- Synthetic histories can verify exact mechanics without relying on unstable field calibration.
- The architecture satisfies D-16 without a learned predictor or a large simulation dependency.

### Costs and limitations

- Current metadata cannot reveal true review-ready times, capacity queues, working hours, effort, complexity, or intervention causality.
- Empirical delays from this repository are dominated by deadline bursts; a baseline resample can reproduce that bias rather than a stable process.
- The 24-hour policy cap assumes the target is achieved for every eligible PR; it does not model staffing feasibility.
- The model's post-review merge-delay invariance is an assumption, not an estimated causal mechanism.
- FR-27's milestone forecast remains a separate weekly-count Monte Carlo function and cannot be treated as validation of this DES.

## Implementation and approval gates

Two independent gates apply before Issue #72 implementation:

1. **ADR gate:** this ADR must be reviewed, approved, and merged before simulator code starts. Until then, status remains Proposed and Issue #73's merge acceptance remains unchecked.
2. **Sprint 4a gate:** Issue #72 says to cut the simulator if Sprint 4a is not green. Current GitHub evidence shows #66 (agreements/interventions), #67 (pulse backend), and #71 (Markdown export) closed, but #68 (pulse UI) remains open. Sprint 4a is therefore not evidenced green. Do not start Issue #72; defer/cut FR-17 until the team verifies the complete gate.

After both gates pass, reviewers must resolve the D-16 calendar ambiguity and the proposed assumptions/thresholds identified above. This ADR does not authorize simulator code, routes, migrations, dependencies, frontend changes, or Issue #74 work.
