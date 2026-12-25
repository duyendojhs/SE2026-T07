# Traceability — FR ↔ Module ↔ Test ↔ Acceptance (SE2026-T07)

**Status:** reconciled after the P0/P1 backend work (findings integration,
consents, dashboard, weekly summary, LLM providers) and before the final
P2 documentation pass. Status scale: `[DONE]` / `[PARTIAL]` / `[PLANNED]`,
with Should/Could/Stretch kept separate from Must.
**Related:** [`01-requirements/mvp-acceptance.md`](01-requirements/mvp-acceptance.md) · [`02-architecture/architecture.md`](02-architecture/architecture.md) · [`BUILD-CONTRACT.md`](BUILD-CONTRACT.md) · [`adr/README.md`](adr/README.md) · [`PRIVACY.md`](../PRIVACY.md)

## 1. Functional requirements

| FR | Requirement | Priority | Module/file | Test / evidence | Status |
|---|---|---|---|---|---|
| FR-01 | GitHub OAuth login, create workspace | Must | `backend/app/auth/`, `api/auth.py` | `test_auth_session.py`, `test_auth_multitenant.py` | Done |
| FR-02 | Install GitHub App, verify `installation_id` belongs to user | Must | `github/app_auth.py`, `auth/service.py`, `api/auth.py` | `test_github_app_auth.py`, `test_auth_multitenant.py` | Done — OAuth login + existing installation `175162542` synced `duyendojhs/SE2026-T07` (`sync_status=ready`); fresh install flow needs GitHub sudo confirmation in a browser |
| FR-03 | 90-day metadata backfill (configurable), resumable | Must | `ingestion/backfill.py` | `test_backfill.py`, `test_milestones.py` | Done |
| FR-04 | Idempotent webhook intake | Must | `github/webhook.py`, `api/webhooks.py`, `worker.py` | `test_webhook.py`, `test_worker.py` | Done |
| FR-05 | Normalize issue/PR/review/commit; filter PRs from issues | Must | `ingestion/normalizer.py`, `ingestion/processor.py` | `test_normalizer.py`, `test_allowlist.py`, `test_milestones.py`, `test_closed_by_attribution.py` | Done |
| FR-06 | Team-level metrics | Must | `metrics/service.py`, `metrics/snapshot.py` | `test_metrics.py`, `test_snapshot.py` | Done |
| FR-07 | Rule engine (YAML DSL, ADR-004) | Must | `rules/` (`engine.py`, `registry.py`, `loader.py`, `runner.py`) | `tests/rules/*`, `test_rule_runner_e2e.py` | Done |
| FR-08 | Findings API + evidence | Must | `models.Finding`, `rules/runner.py`, `api/findings.py` | `test_findings_api.py`, `test_rule_runner_e2e.py` | Done |
| FR-09 | Overview dashboard | Must | `api/dashboard.py`, `metrics/cache.py`, `frontend/src/features/dashboard/` | `test_dashboard_progress_api.py`, `frontend/tests/dashboard-page.test.tsx` | Done — API (KPIs, weak signal, top 3, cache, fallback) and `/` page |
| FR-10 | Weekly summary with citations | Must | `ai/` (`facts.py`, `prompt.py`, `validator.py`, `service.py`, `providers.py`, `eval.py`), `api/summary.py` | `test_weekly_summary_api.py`, `test_weekly_summary_facts.py`, `test_weekly_summary_service.py`, `test_llm_providers.py`, `docs/04-quality/llm-eval-results.md` | Done (template path default and `LLM_ENABLED=false` in code; OpenRouter free-model eval passed 20/20 on 2026-12-17, so the LLM path can be enabled by env) |
| FR-11 | Audit log + privacy statement | Must | `audit/service.py`, `consents/service.py`, `api/consents.py`, `PRIVACY.md`, `frontend/content/PRIVACY.md` | `test_audit.py`, `test_audit_api.py`, `test_fixtures_privacy.py`, `test_consents_api.py`, `frontend/tests/privacy-page.test.tsx` | Done — audit, consents, `PRIVACY.md` and the static `/privacy` page (byte-identical copy check) |
| FR-12 | Rate-limit handling + retry | Must | `github/client.py` | `test_rate_limit.py` | Done |
| FR-13 | Offline mocks + rule tests | Must | `backend/tests/fixtures/`, `mocks/`, `tests/rules/` | `test_backfill.py`, `test_webhook.py`, `test_mock_github_client.py`, `tests/rules/*` | Done |
| FR-14 | Working agreement | Should | `api/coaching.py`, `rules/agreement_catalog.py`, `rules/engine.py`, `rules/runner.py`, `frontend/src/features/coaching/` | `test_coaching_api.py`, `tests/rules/test_rule_evaluator.py`, `tests/rules/test_rule_runner_e2e.py`, `frontend/tests/coaching-page.test.tsx` | Done — API, canonical metric catalog, agreement-aware rule threshold overrides, and `/coaching` UI |
| FR-15 | Intervention ledger | Should | `api/coaching.py`, `frontend/src/features/coaching/` | `test_coaching_api.py`, `frontend/tests/coaching-page.test.tsx` | Done — API and `/coaching` ledger UI with inline 21-day effect check |
| FR-16 | Contribution map (symmetric, score-free, ADR-009) | Must | `contributions/service.py`, `api/contribution_map.py`, `frontend/src/features/contribution-map/` | `test_contribution_map.py`, `test_closed_by_attribution.py`, `test_consents_api.py`, `frontend/tests/contribution-map-page.test.tsx` | Done — API and `/contribution-map` page |
| FR-16b | Collaboration graph | Should | `graph/service.py`, `api/collaboration_graph.py` | `test_collaboration_graph.py` | Done |
| FR-17 | Simulator + backtest | Could | `simulator/` (`models.py`, `engine.py`, `backtest.py`), `api/simulator.py` | `test_simulator.py`, `docs/adr/ADR-007-simulator-des.md` | Done — stdlib `heapq` DES simulator (`<=24h` review policy, common random numbers, 95% simulation intervals, zero-safe MAPE/MAE backtest) and tenant-scoped `GET /simulator/review-24h` endpoint |
| FR-18 | Synthetic teams + benchmark | Could | `backend/app/benchmark/` | `backend/tests/benchmark/`, `docs/04-quality/benchmark-results.md` | Done — 65-team deterministic synthetic regression & boundary suite (`min_F1=0.941`, per `ADR-010`); optional blind human labeling track descoped (not required by the assignment) |
| FR-19 | Transparency + hash-chain verify | Should | `audit/service.py`, `api/tenants.py` | `test_audit_api.py` | Done |
| FR-20 | Markdown/PDF export | Could | `exports/service.py`, `api/exports.py`, `frontend/src/features/progress/ProgressView.tsx` | `test_exports.py`, `frontend/tests/progress-page.test.tsx` | Done — Markdown progress export API and authenticated Blob download on `/progress` |
| FR-21 | Q&A on facts: fixed metrics/findings lookups, citations, missing-data refusal | Stretch | `ai/qa.py`, `api/qa.py`, `frontend/src/features/weekly-summary/FactsQaPanel.tsx` | `test_qa_api.py`, `frontend/tests/weekly-summary-page.test.tsx` | Done — allowlisted EN/VI intent matching, citations/refusal API, and `FactsQaPanel` on `/weekly-summary` |
| FR-22 | Weekly pulse + Perception Gap | Should | `api/pulse.py`, `ingestion/retention.py`, `frontend/src/features/pulse/` | `test_pulse_api.py`, `test_retention.py`, `frontend/tests/pulse-page.test.tsx` | Done — pulse survey, suppressed aggregate, and Perception Gap card on `/pulse` |
| FR-23 | Repo Replay timeline | Could | `frontend/src/features/progress/RepoReplay.tsx`, `replay.ts` | `frontend/tests/progress-replay.test.ts`, `frontend/tests/progress-page.test.tsx`, `frontend/tests/repo-replay-disclosure.test.tsx`; local synthetic metadata verification | Done — merged via #202 (closes #78); expandable, selectable, retryable eight-week metadata timeline; closure counts reflect each issue's latest recorded closure date rather than immutable event history |
| FR-24 | Progress report (issues/PRs/milestone) | Must | `api/dashboard.py` (`/progress`), `metrics/service.py`, `frontend/src/features/progress/` | `test_dashboard_progress_api.py`, `test_metrics.py`, `frontend/tests/progress-page.test.tsx` | Done — API (4-week series, milestones `x/y`, hidden empty, no-milestone fallback, `scope_change` unknown) and `/progress` page |
| FR-25 | Review depth; rule independent of AI flag | Should | `rules/review_depth.py`, `ingestion/ai_signal.py`, `consents/service.py` | `test_ai_signal.py`, `tests/rules/test_review_depth_rule.py`, `test_consents_api.py` | Done |
| FR-26 | Readiness map (module x member) | Should | `readiness/service.py`, `api/readiness.py` | `test_readiness.py`, `test_pr_files.py` | Done |
| FR-27 | Milestone forecast (P50–P80) | Should | `metrics/forecast.py`, `frontend/src/features/progress/ProgressView.tsx` | `test_forecast.py`, `frontend/tests/progress-page.test.tsx` | Done — forecast API and Milestone Forecast cards on `/progress` |
| FR-28 | Issue closer attribution (`closed_by_login`) | Must | `models.Issue`, `ingestion/normalizer.py`, `ingestion/processor.py`, `ingestion/backfill.py`, `api/contribution_map.py` | `test_closed_by_attribution.py` | Done — webhook sender, issue `closed_by`, backfill preservation, closer-based map counts with assignee fallback; migration `a3b4c5d6e7f8` |

## 2. Consent & privacy controls (ADR-013)

| Scope | Alias | Default | Withdrawal effect | Evidence |
|---|---|---|---|---|
| `ingestion` | a | Not granted (opt-in active grant enforced, #271/#289) | Enqueues the member purge job (inline fallback if worker/Redis unavailable); daily retention sweep is the 24h backstop. Pulse rows deleted, logins anonymized across tenant-scoped metadata, assignees scrubbed, member anonymized, consents stamped withdrawn | `test_consents_api.py`, `test_retention.py`, `test_worker.py`, `test_privacy_retention.py` |
| `contribution_map` | b | Not granted | Row disappears immediately from the contribution map/graph/readiness; findings, exports and dashboard stay available | `test_contribution_map.py`, `test_consents_api.py` |
| `ai_signal` | c | Not granted (workspace flag needs every active member) | Flag turns off, `ai_signal`/`ai_signal_reason`/`ai_coauthored` cleared for the tenant, rules rerun; `review_too_fast` still fires without `ai_annotation`. Re-grant does not backfill until the next sync | `test_consents_api.py`, `test_ai_signal.py`, `test_rule_runner_e2e.py`, `test_dashboard_progress_api.py` |

Invariants: no per-person score/rank/finding; contribution map sorted by
login only with no total; no PAT/long-term tokens stored; every business
query filters `tenant_id` from the session; LLM only narrates code-computed
facts with citations and validator/template fallback; banned content keys
never stored or logged (`test_fixtures_privacy.py`, `test_allowlist.py`,
`test_tenant_isolation.py`, `test_findings_api.py`, `test_dashboard_progress_api.py`).

## 3. Mandatory assignment evidence

| Evidence | Where | Status |
|---|---|---|
| API mocks | `backend/tests/fixtures/github_metadata.json`, `mocks/`, `httpx.MockTransport` | Done |
| Rule tests | `backend/tests/rules/` | Done — 11 test modules (stale issue/PR, WIP limit, review concentration/latency/depth, module coverage risk, loader, evaluator, determinism) |
| Rate-limit handling | `github/client.py` | Done — `test_rate_limit.py` (403/`Retry-After`, exhaustion) |
| Audit log | `audit/service.py` | Done — canonical JSON hashes + external checkpoint anchor (`AUDIT_CHECKPOINT_PATH`) |
| Privacy statement | `PRIVACY.md`, `/privacy` | Done — content complete (scopes, withdrawal, AI flag, transient in-memory reads, 24h deletion, legal note); `/privacy` serves the committed copy and a vitest test enforces byte equality |

## 4. ADR coverage

| ADR | Decision | Status |
|---|---|---|
| ADR-001…006, ADR-008 | Monolith, multi-tenant, metadata-only, rule DSL, LLM narrates, PostgreSQL, audit chain | Accepted (merged S0/S1) |
| ADR-009 | No individual score/ranking | Accepted |
| ADR-007 | Simulator as DES | Write before S4 (planned) |
| ADR-010…013 | Level-5 evidence, pulse, audit archive, contribution-map consent | Accepted / implemented for consent (ADR-013) |

## 5. Open items

1. FR-02: live OAuth login and sync are confirmed on 2026-12-17 (`installation_id=175162542`, tenant `se2026-t07`, repo `duyendojhs/SE2026-T07`, `sync_status=ready`, 71 issues / 95 PRs / 101 reviews / 195 comments / 83 commits, 0 errors). Re-running the install callback/settings page still needs GitHub sudo confirmation in a browser; the App setting "Request user authorization during installation" is enabled.
2. FR-10: the 20-case eval passed 20/20 on 2026-12-17 against the OpenRouter free model `z-ai/glm-5.3:free` (faithfulness 1.000, citation 1.000, refusal 1.000), so the documented opt-in is to set `LLM_ENABLED=true` with the model/key env vars. `LLM_ENABLED=false` remains the safe default in code and `.env.example` (see `docs/04-quality/llm-eval-results.md`).
3. NFR-12: tenant-isolation tests cover auth/install ownership, findings, dashboard/progress, summary, consents, retention, purge and the contribution map; keep adding a case for every new `tenant_id` table.
4. CI runs full-stack container boot smoke (`docker-fullstack-smoke`), full-page Chromium Playwright E2E checks (`frontend-ui`, expanded via #294) and security/image scans (`Security Gate`). The browser checks run the production standalone build with synthetic API data across all routes and main user paths (layout, keyboard, axe checks, and no 5xx from any page). They are not an end-to-end acceptance test against a real backend.
5. Offline dual-mode sandbox (`DEMO_MODE`, fail-closed in production) merged in Wave P4b (#292).
6. 150-day live aggregate snapshot (`duyendojhs/SE2026-T07`, `2026-12-24`) captured in `docs/field-study.md` with prospective 21-day intervention window starting `2026-12-25`.
