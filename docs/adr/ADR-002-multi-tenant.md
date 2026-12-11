# ADR-002 — Multi-tenant by `tenant_id`

- **Status:** Accepted
- **Date:** 2026-10-21
- **Deciders:** SE2026-T07 — Entropy

## Context

The product serves **one team per workspace**, but data must stay isolated between teams if several teams share the infrastructure. There is no lecturer dashboard and no cross-team comparison.

## Decision

- Every business table carries `tenant_id`.
- Every read/write query filters by `tenant_id`.
- `tenants` is the root table; the workspace is resolved from its slug.
- No API returns cross-tenant aggregates.
- PostgreSQL Row-Level Security may be enabled later; application-level filtering is mandatory from S1.

## Consequences

- No data leakage between teams.
- Slightly higher query and test complexity everywhere.
- Permanent test: a query missing `tenant_id` must fail.
- No team-comparison dashboard, even with many tenants.
