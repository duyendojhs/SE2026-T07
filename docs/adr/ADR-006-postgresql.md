# ADR-006 — PostgreSQL instead of a graph database

- **Status:** Accepted
- **Date:** 2026-10-25
- **Deciders:** SE2026-T07 — Entropy

## Context

The product stores GitHub metadata, findings, the audit hash chain, agreements, interventions, and pulse responses. Most queries filter by `tenant_id`, repo, time range, and status. Graphs are one S3 presentation layer, not the data source. The team is small, operating cost must stay low, and audit needs clear transactions.

## Decision

Use **PostgreSQL 16** as the single MVP datastore:

- Every business table carries `tenant_id`; composite indexes start with `tenant_id` for tenant-scoped queries.
- UUID primary keys, `timestamptz` timestamps, JSONB for filtered payloads.
- Member/review/comment/commit relations use foreign keys; graph views are built by query/aggregation at the application layer.
- No Neo4j or separate graph database in the MVP.

## Consequences

- One database, one migration chain, simple backup and access control.
- Complex graph queries may be slower; add materialized views or aggregate tables before considering a graph DB.
- If a graph store is split out later, PostgreSQL remains the source of truth and the `tenant_id` contract does not change.
