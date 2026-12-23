# Simulator architecture

The API resolves a session, tenant slug, tenant UUID, and repository UUID using the existing FastAPI dependencies and SQLModel tables. Repository lookup includes both repository and authenticated tenant IDs and returns 404 for a missing or cross-tenant repository.

`backend/app/simulator/models.py`, `observation.py`, `censoring.py`, and `core.py` contain the frozen Method C typed input, strict cutoff projection, competing-risk transition model, and deterministic event scheduler. The extraction adapter queries only PR identity/lifecycle timestamps, draft state, and review state/timestamp plus a transient bot marker. It does not read comment, commit, patch, file, or review-body content. `service.py` is pure Python and has no database or network access.

Until decisions are approved, `historical` is fail-closed and returns `chronology_not_approved`. Synthetic scenario runs use registered generated histories and known seed behavior. They do not read repository records despite requiring a tenant-authorized repository selection for consistent product access.

The API does not persist requests or results. It bounds seeds, replications (10–500), and horizon (2–12 weeks). The fixed synthetic workload is 12 arrivals per replication. There is no migration or runtime dependency. The frontend uses existing React, fetch, and UI components without a chart package.

The Method C multi-state model distinguishes review, merge, and unmerged close competing outcomes; retains right-censored open states and carry-in state; truncates lifecycle facts strictly before calibration cutoff; and pairs scenarios on the same seeded simulation output. Conditional simulation percentiles describe only the stochastic run under those fixed assumptions.
