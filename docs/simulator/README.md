# Conditional team scenario simulator (sandbox implementation)

The simulator is an isolated, local implementation rehearsal based on the frozen Method C bundle. It is not approved for production integration. The branch is `feat/72-des-simulator`; its source snapshot derives from main `baa2e846cc98c427834cc7f6e0a6dcbdd6fc34eb`.

## What the feature does

The synthetic mode runs a deterministic, seeded discrete-event model for a baseline and a hypothetical scenario that caps first-review latency at 24 elapsed hours. The same generated forecast is used for both sides of each replication. Outputs contain only team-level aggregates, paired differences, counts, and conditional simulation percentiles.

The simulator is not a calibrated forecast of actual team performance. It does not model reviewer capacity or resource contention and does not establish a causal effect. Historical calibration remains unavailable until the team approves ADR-007 and the D-16 chronology, event eligibility, review-ready proxy, and calibration sufficiency rules. The UI preserves this unavailable state.

Method C V3 empirical predictive coverage was 82.9%; the preregistered predictive coverage criterion failed. A test pass for this implementation does not change that research result. Percentiles are conditional simulation intervals, not calibrated prediction intervals; nominal 95% simulation percentiles do not have verified 95% real-world coverage.

## Running locally

Use the repository's normal backend and frontend development environments. The workspace currently has no Python test dependencies installed and npm's offline cache is incomplete; see the implementation results report for exact verification status. No package was installed by this rehearsal.

The API is tenant-scoped:

- `POST /api/v1/tenants/{slug}/simulator/scenario-runs`
- `POST /api/v1/tenants/{slug}/simulator/backtests`

Both endpoints require an authenticated `owner` or `member` session. The historical scenario mode returns an explicit `unavailable` response. The synthetic fixture registry does not accept client-supplied records or truth labels.

## Source and architecture

- `backend/app/simulator/`: frozen Method C mechanics plus a pure synthetic orchestration service and an allowlisted metadata adapter.
- `backend/app/api/simulator.py`: authentication, role checks, repository ownership check, bounded request schema, and aggregate-only response boundary.
- `frontend/src/features/simulator/SimulatorPanel.tsx`: controls, result summaries, retry/error states, and limitations.
- `backend/tests/test_simulator_*.py` and `frontend/tests/simulator-panel.test.tsx`: synthetic mechanics, API isolation, privacy, and UI regression cases.

No schema migration, persisted simulation data, GitHub call, external runtime dependency, per-PR response, member score, or source/comment content is part of this implementation.
