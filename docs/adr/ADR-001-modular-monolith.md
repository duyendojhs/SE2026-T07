# ADR-001 — Modular monolith instead of microservices

- **Status:** Accepted
- **Date:** 2026-10-21
- **Deciders:** SE2026-T07 — Entropy

## Context

The team has 4 members and roughly 9–10 weeks to ship. The product needs a GitHub App, rule engine, dashboard, audit, and benchmark running together. Microservices would add operating, debugging, and CI cost with no clear benefit at this scale.

## Decision

Use a **modular monolith**:

- FastAPI for the backend.
- PostgreSQL 16 for data.
- Redis + ARQ for background jobs.
- Next.js 14 for the frontend.
- Internal packages: `github/`, `ingestion/`, `metrics/`, `rules/`, `graph/`, `coaching/`, `pulse/`, `simulation/`, `ai/`, `audit/`, `exports/`.

No microservices, no separate message bus, no service mesh.

## Consequences

- Single Docker Compose deployment.
- Easy offline testing on personal machines.
- Module boundaries are enforced by package convention and review; there is no network boundary.
- A worker or heavy module can be extracted later. Not before it is needed.
