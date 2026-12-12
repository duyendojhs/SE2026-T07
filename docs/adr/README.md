# Architecture Decision Records

Architecture decisions for SE2026-T07. An ADR is superseded only by a newer ADR; history is never rewritten.

| ADR | Decision | Status |
|---|---|---|
| [ADR-001](ADR-001-modular-monolith.md) | Modular monolith instead of microservices | Accepted (frontend version superseded by ADR-014) |
| [ADR-002](ADR-002-multi-tenant.md) | Multi-tenant by `tenant_id` | Accepted |
| [ADR-003](ADR-003-metadata-only.md) | Metadata-only + field allowlist | Accepted |
| [ADR-004](ADR-004-rule-dsl.md) | YAML rule DSL instead of hard-coding | Accepted |
| [ADR-005](ADR-005-llm-narrates.md) | LLM narrates only, never computes | Accepted |
| [ADR-006](ADR-006-postgresql.md) | PostgreSQL instead of graph DB | Accepted |
| [ADR-007](ADR-007-simulator-des.md) | Discrete-event simulation for team-level review scenarios | Proposed |
| [ADR-008](ADR-008-audit-hash-chain.md) | Append-only audit hash chain | Accepted |
| [ADR-009](ADR-009-no-individual-score.md) | No individual score/ranking | Accepted |
| [ADR-010](ADR-010-level5-evidence.md) | Level-5 evidence = field study + 60-team benchmark | Accepted |
| [ADR-011](ADR-011-pulse-pseudonymous.md) | Pulse: pseudonymous to server, anonymous to team | Accepted |
| [ADR-012](ADR-012-audit-archive.md) | Audit archive + checkpoint retention (never purge) | Accepted |
| [ADR-013](ADR-013-consent-and-ai-flag.md) | Consent model + AI-flag unanimity gate | Accepted |
| [ADR-014](ADR-014-next-version-pin.md) | Frontend pin Next.js 16.4.5 (supersedes ADR-001 version line, D-01 pin) | Accepted |
| [ADR-015](ADR-015-frontend-module-boundaries.md) | Frontend module boundaries (#136) | Proposed; candidate implementation authorized, team acceptance pending |

ADR-007 is proposed and requires team approval and merge before simulator implementation starts. The separate Sprint 4a gate must also be green before Issue #72 proceeds.
