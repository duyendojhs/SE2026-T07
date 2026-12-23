# Known limitations

1. Governance: ADR-007 remains Proposed; Sprint 4a green evidence and several D-16/ADR decisions are missing. Historical calibration and official PR delivery remain blocked.
2. Predictive validity: Method C V3 achieved 82.9% empirical coverage and failed the frozen predictive coverage criterion. No claim of calibrated forecasting is made.
3. Data semantics: current storage lacks draft-to-ready/review-request history. PR creation time is not an approved review-ready proxy. The extractor marks only submitted `APPROVED` and `CHANGES_REQUESTED` reviews as qualifying; this policy needs team approval.
4. Reviewer identity: bot detection uses a `[bot]` login suffix. Bot-first then human-review histories cannot be fully represented by the current one-first-review input and are treated conservatively.
5. Capacity and causality: no reviewer capacity, resource contention, workload reassignment, or causal effect is modeled.
6. Simulation intervals: percentiles are conditional stochastic simulation spread, not bootstrap confidence intervals or calibrated prediction intervals.
7. Synthetic backtest: four fixed aggregate evaluation units are intentionally small and do not validate generalization or real teams.
8. Verification: the supplied runtime lacks pytest, SQLModel/FastAPI, Ruff, and Mypy; npm's offline cache lacks `zod-validation-error`. Backend compileall and standard-library mechanics assertions passed; full backend/frontend checks and screenshots remain unverified.
9. No schema migration, database persistence, new runtime dependency, or GitHub request is introduced.
