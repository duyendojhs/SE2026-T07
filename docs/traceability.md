# Traceability — FR ↔ Module ↔ Test ↔ Acceptance (SE2026-T07)

**Status:** reconciled at S1 (main + docs PRs). Status scale: `[DONE]` / `[PARTIAL]` / `[PLANNED]`, with Should/Could/Stretch kept separate from Must.
**Related:** [`01-requirements/mvp-acceptance.md`](01-requirements/mvp-acceptance.md) · [`02-architecture/architecture.md`](02-architecture/architecture.md) · [`BUILD-CONTRACT.md`](BUILD-CONTRACT.md) · [`adr/README.md`](adr/README.md)

## 1. Functional requirements

| FR | Requirement | Priority | Module/file | Test / evidence | Status |
|---|---|---|---|---|---|
| FR-01 | GitHub OAuth login, create workspace | Must | `backend/app/auth/`, `api/auth.py` | `test_auth_session.py` | Done |
| FR-02 | Install GitHub App, verify `installation_id` belongs to user | Must | `github/app_auth.py`, `api/auth.py` | `test_github_app_auth.py` | Partial — live install unconfirmed |
| FR-03 | 90-day metadata backfill (configurable), resumable | Must | `ingestion/backfill.py` | `test_backfill.py` | Done |
| FR-04 | Idempotent webhook intake | Must | `github/webhook.py`, `api/webhooks.py` | `test_webhook.py` | Done |
| FR-05 | Normalize issue/PR/review/commit; filter PRs from issues | Must | `ingestion/normalizer.py` | `test_normalizer.py`, `test_allowlist.py` | Partial — `pull_request` filtering missing |
| FR-06 | Team-level metrics | Must | `metrics/` (not created) | — | Planned (S2) |
| FR-07 | Rule engine (YAML DSL, ADR-004) | Must | `rules/` (not created) | `backend/tests/rules/` (empty) | Planned (S2) |
| FR-08 | Findings API + evidence | Must | `models.Finding`; API not yet exposed | — | Planned (S2) |
| FR-09 | Overview dashboard | Must | `frontend/` (skeleton) | — | Planned (S3) |
| FR-10 | Weekly summary with citations | Must | `ai/` (not created) | — | Planned (S3) |
| FR-11 | Audit log + privacy statement | Must | `audit/`, `PRIVACY.md` | `test_audit.py`, `test_audit_api.py`, `test_fixtures_privacy.py` | Partial — `/privacy` page missing |
| FR-12 | Rate-limit handling + retry | Must | `github/client.py` | `test_rate_limit.py` | Done |
| FR-13 | Offline mocks + rule tests | Must | `backend/tests/fixtures/`, `mocks/` | `test_backfill.py`, `test_webhook.py` | Partial — rule tests missing |
| FR-14 | Working agreement | Should | `models.Agreement` | — | Planned (S4a) |
| FR-15 | Intervention ledger | Should | `models.Intervention` | — | Planned (S4a) |
| FR-16 | Contribution map (symmetric, score-free, ADR-009) | Must | `contributions/` (not created) | — | Planned (S2–S3) |
| FR-16b | Collaboration graph | Should | `graph/` (not created) | — | Planned (S3) |
| FR-17 | Simulator + backtest | Could | `simulation/` (not created) | — | Planned (S4b) |
| FR-18 | Synthetic teams + benchmark | Could | generator/benchmark (not created) | — | Planned (S5) |
| FR-19 | Transparency + hash-chain verify | Should | `audit/service.py`, `api/tenants.py` | `test_audit_api.py` | Partial — canonical JSON + external checkpoint missing |
| FR-20 | Markdown/PDF export | Could | `exports/` (not created) | — | Planned (S4a) |
| FR-21 | Q&A on facts | Stretch | `ai/` (not created) | — | Planned if time (S5) |
| FR-22 | Weekly pulse + Perception Gap | Should | `models.PulseResponse` | — | Planned (S4a) |
| FR-23 | Repo Replay timeline | Could | — | — | Planned if time (S5) |
| FR-24 | Progress report (issues/PRs/milestone) | Must | `metrics/` + dashboard | — | Planned (S2 backend, S3 UI) |
| FR-25 | Review depth; rule independent of AI flag | Should | `rules/` + `pr.ai_signal` (no column yet) | — | Planned (S2 rule, S3 UI) |
| FR-26 | Readiness map (module x member) | Should | `pr_files` (no table yet) | — | Planned (S3, conditional) |
| FR-27 | Milestone forecast (P50–P80) | Should | `metrics/` | — | Planned (S3) |

## 2. Mandatory assignment evidence

| Evidence | Where | Status |
|---|---|---|
| API mocks | `backend/tests/fixtures/github_metadata.json`, `httpx.MockTransport` | Partial — per-edge-case fixtures still needed |
| Rule tests | `backend/tests/rules/` | Planned — directory exists, no tests yet |
| Rate-limit handling | `github/client.py` | Done — `test_rate_limit.py` (403/`Retry-After`, exhaustion) |
| Audit log | `audit/service.py` | Done — canonical JSON hashes + external checkpoint anchor (`AUDIT_CHECKPOINT_PATH`) |
| Privacy statement | `PRIVACY.md` | Partial — web `/privacy` page missing |

## 3. ADR coverage

| ADR | Decision | Status |
|---|---|---|
| ADR-001…006, ADR-008 | Monolith, multi-tenant, metadata-only, rule DSL, LLM narrates, PostgreSQL, audit chain | Accepted (merged S0/S1) |
| ADR-009 | No individual score/ranking | Accepted |
| ADR-007 | Simulator as DES | Write before S4 |
| ADR-010…013 | Level-5 evidence, pulse, audit archive, contribution-map consent | Write before S4a/S5/S2 per `docs/adr/README.md` |

## 4. Partial items to close next sprint

1. FR-05: filter `pull_request` objects out of `issues` + dedupe test.
2. FR-11/FR-19: `/privacy` page still missing (hash-chain canonicalisation + external checkpoint anchor done via #58).
3. FR-13: rule tests in `backend/tests/rules/` when the rule engine lands (FR-07).
4. FR-02: confirm live installation with a real App credential (or record `[PLANNED]` with video if blocked).
5. NFR-12: extend tenant-isolation tests from the repo list to every `tenant_id` table.
