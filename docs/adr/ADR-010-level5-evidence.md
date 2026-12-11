# ADR-010 — Level-5 evidence = field study + benchmark

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** SE2026-T07 — Entropy
- **Related:** BUILD-CONTRACT §7–8, D-14; `docs/field-study.md`; issues #75 (benchmark), #80 (this ADR)

## Context

The project targets evidence level 4–5. Level 4 evidence exists once the rule engine, findings API, and offline tests run on real ingested data. Level 5 requires evidence that the rules detect collaboration problems correctly and that the field deployment behaves as reported. Without a written bar, any demo can be called level 5. This ADR fixes the bar before S5 execution starts.

## Decision

Level-5 evidence requires all three artifacts below. No artifact substitutes for another.

### 1. Field study on the T07 repository

- A descriptive field-study report exists (`docs/field-study.md`) and states its limits.
- Fallback rule (D-14): if T07 has < 4 weeks of data or < 3 merged PRs, there is no quantitative pre/post and no effectiveness percentages. Evidence is limited to semi-structured interviews, aggregate pulse (n ≥ 3), the synthetic benchmark, and qualitative observation. The report states: "Insufficient data to judge effectiveness; results are descriptive only."
- When data suffices: 3-week pre/post with median + bootstrap CI; `n < 5` → no percentages; interrupted time series only at ≥ 8 weekly points and ≥ 3 post-intervention points; no causal claims; N=1, reflexivity, Hawthorne effect, and deadline/exam confounders stated explicitly.

### 2. Synthetic benchmark (60 teams)

- 60 teams: 7 archetypes × 8 = 56, plus 4 mixed edge teams (1 noisy, 1 missing-data, 1 bot-heavy, 1 revert-heavy).
- Fixed seeds; the dataset manifest is recorded as `benchmark/manifest.json` with a content hash.
- Ground truth comes from the generator, never from an LLM. Runs are offline; no GitHub calls.
- Report metrics per rule: precision, recall, F1, false-positive rate, and calibration where confidence exists. False positives and false negatives are listed with the responsible rule version.
- Results reproduce from seed + manifest. The benchmark never grades students.

### 3. Reports

- Field-study report and benchmark report are both merged under `docs/` before any level-5 claim is made.
- Each report names its data window, sample sizes, rule versions, and limits. A number without `n` does not count as evidence.

### Gate

This ADR merges before S5 execution starts. Benchmark execution (#75) and any effectiveness claim in the final report must cite this ADR.

## Consequences

- The synthetic-data generator becomes an S5 blocker: no benchmark artifact can exist without it.
- Effectiveness language is restricted to the evidence class actually produced. Descriptive-only data cannot be reported as effectiveness.
- A level-5 claim without the benchmark report, the field-study report, and the manifest hash is rejected in review.
