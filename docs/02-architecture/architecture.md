# Architecture — GitHub Project Coach (SE2026-T07)

**Status:** in-repo architecture document, reconciled after P0–P2. Backend modules (metrics, rules, AI, contributions, consents, dashboard, summary) and the workspace frontend pages are implemented; future extensions are marked as targets, not implemented capabilities.
**Related:** [`data-model.md`](data-model.md) · [`consent-withdrawal-lifecycle.md`](consent-withdrawal-lifecycle.md) · [`sequences.md`](sequences.md) · [`../01-requirements/use-cases.md`](../01-requirements/use-cases.md) · [`../adr/`](../adr/README.md) · [`../BUILD-CONTRACT.md`](../BUILD-CONTRACT.md)

Foundations: [ADR-001 modular monolith](../adr/ADR-001-modular-monolith.md) · [ADR-006 PostgreSQL](../adr/ADR-006-postgresql.md) · [ADR-003 metadata-only](../adr/ADR-003-metadata-only.md).

---

## 1. C4 — System Context

```mermaid
flowchart LR
  LEAD([Team lead])
  MEM([Member])
  subgraph COACH[GitHub Project Coach]
    WEB[Next.js Frontend<br/>dashboard - findings - contribution map]
    API[FastAPI Backend<br/>modular monolith]
    DB[(PostgreSQL 16<br/>metadata - findings - audit)]
    REDIS[(Redis + ARQ<br/>queue - cache)]
  end
  GH[GitHub App / REST / GraphQL<br/>webhooks]
  LLM[LLM provider - optional<br/>filtered facts only]
  MEM -->|HTTPS| WEB
  LEAD -->|HTTPS| WEB
  WEB -->|REST JSON| API
  API --> DB
  API --> REDIS
  API -->|REST/GraphQL + webhook| GH
  API -.->|facts JSON, never code| LLM
```

## 2. C4 — Container

```mermaid
flowchart TB
  subgraph BROWSER[Browser]
    FE[frontend/ - Next.js 16.4.6 App Router<br/>TypeScript - Tailwind]
  end
  subgraph MONOLITH[Backend modular monolith - FastAPI]
    API2[api/<br/>REST endpoints]
    AUTH[auth/<br/>OAuth - session - tenant]
    GHc[github/<br/>client - rate limit - allowlist]
    ING[ingestion/<br/>backfill - webhook - normalizer]
    AUD[audit/<br/>hash chain - verify]
    FUT[metrics/ contributions/ rules/ ai/<br/>snapshots - rules - narration]
  end
  FE -->|REST JSON| API2
  API2 --> AUTH
  API2 --> ING
  AUTH --> GHc
  ING --> GHc
  ING --> FUT
  FUT --> API2
  API2 --> AUD
  API2 --> DB2[(PostgreSQL)]
  ING --> DB2
  API2 -. "facts only" .-> LLM2[LLM provider - optional]
```

## 3. Current state vs target

The table reflects the code merged through P2. External live steps (real
GitHub App install, funded LLM key) are verified manually and are not claimed
by offline tests.

| Area | Documented implementation | Target | Location |
|---|---|---|---|
| API (`/health`, `/ready`, `/api/v1/...`) | Present — auth, repos/sync, findings, dashboard, progress, contribution map, consents, summary, audit, graph, readiness, coaching (`api/coaching.py`), pulse (`api/pulse.py`), simulator (`api/simulator.py`), exports, allowlisted Q&A | Maintain contracts | `backend/app/api/` |
| OAuth auth + session + tenant resolution | Present — ownership check on install; tenant from session | Live browser install confirmation | `backend/app/auth/` |
| GitHub client: rate limit, retry, allowlist, ETag | Present | GraphQL `pr_files` only if readiness map needs it | `backend/app/github/` |
| Ingestion: backfill (`BACKFILL_DAYS=150` prod default), webhook, normalizer + strip, sync fencing | Present — PR filtering, milestones, closer attribution (`closed_by_login`), AI trailer detection, atomic conditional SQL `UPDATE` sync ownership + heartbeat + token fencing (`sync_lock.py`) | Keep event coverage tests | `backend/app/ingestion/` |
| Audit hash chain + verify API | Present — canonical JSON + external checkpoint | Maintain archive policy | `backend/app/audit/` |
| Schema + migrations | Present through `c1d2e3f4a5b6` (`repository_sync_ownership_fencing`, chained after `b9e8d7c6a502` `sync_started_at`, `a8d7c6e5f401` `issue_title_undo`, `f7a8b9c0d1e2` withdrawal markers, and merge `e6f7a8b9c0d1`) | Add a chained migration for every schema change | `backend/app/models.py`, `backend/alembic/` |
| Metrics / contributions / rules | Present — snapshots, weak-signal `n < 6`, rules registry/runner, contribution map (consent-gated) | Keep rule tests and determinism | `backend/app/{metrics,contributions,rules}/` |
| AI narration + fallback | Present - facts, prompt, validator, Mock/OpenAI/Gemini adapters, daily budget, 20-case eval; template default with LLM off, OpenRouter free-model eval passed 20/20; FR-21 Q&A uses fixed metric/findings lookups, safe facts, citations, and refusal | Keep eval report current; preserve the unverified S3–S4a gate caveat for Stretch FR-21 | `backend/app/ai/`, `backend/app/api/qa.py` |
| Workspace frontend | Present — `/`, `/progress`, `/findings`, `/findings/[id]`, `/contribution-map`, `/weekly-summary`, `/settings/consents`, `/transparency`, `/privacy`, `/login`, `/install`, `/not-authorized`; offline tests | Browser/Docker runtime acceptance | `frontend/src/`, `frontend/tests/` |
| ARQ worker service in compose | Present | Keep retry/backoff coverage | `compose.yml`, `backend/app/worker.py` |
| Web service in compose | Present — runtime `API_ORIGIN` in `compose.coolify.yml`, build-arg `NEXT_PUBLIC_API_ORIGIN` in local `compose.yml` | Runtime acceptance | `compose.yml`, `compose.coolify.yml`, `frontend/` |

## 4. Components and responsibilities

### 4.1. Backend modules

| Module | Responsibility | Must not | Status |
|---|---|---|---|
| `api/` | REST endpoints, validation (including `coaching.py`, `pulse.py`, `simulator.py`) | Heavy business logic | Present |
| `auth/` | OAuth, session, RBAC, tenant resolution | Business GitHub API calls | Present |
| `github/` | Client, per-installation token, rate limit, retry, field allowlist | Compute metrics | Present |
| `ingestion/` | Backfill (`BACKFILL_DAYS=150` prod default), webhook, normalize, idempotency, `sync_lock.py` (atomic conditional SQL `UPDATE` sync ownership + heartbeat + token fencing) | Decide rules | Present |
| `metrics/` | Team metrics, censoring, `n`, weak signal (`n < 6`), cache | Call the LLM | Present |
| `contributions/` | Person x activity counts, symmetric display, closer attribution with assignee fallback | Scores, ranking, composite indices | Present |
| `rules/` | YAML DSL, evaluator, registry, evidence | Touch the DB directly (receives facts) | Present |
| `ai/` | Prompt, grounding, citation, validator, providers, budget, eval, template fallback | Compute numbers, rank findings | Present (LLM off by default) |
| `audit/` | Append-only hash chain, verify | Allow edit/delete | Present |
| `graph/`, `readiness/`, `exports/` | Should/Could extension services | — (see traceability) | Present |
| `simulator/` | Stdlib `heapq` DES simulator and backtest harness (`models.py`, `engine.py`, `backtest.py`; `ADR-007` Accepted) | Touch the DB directly | Present |

### 4.2. Frontend modules

| Module | Responsibility | Must not | Status |
|---|---|---|---|
| `src/app` | Single App Router, document/workspace layouts and composition | Own business logic or imply authentication | Implemented candidate |
| `src/shared` | Consumed shell/UI components and navigation | Import app/features/domain or own business fetching | Implemented candidate |
| `src/features` | Feature UI and data adapters for dashboard, progress, findings, map, consents, summary, privacy, transparency | Import app or private cross-feature implementations | Implemented |
| `src/domain` | Reserved for shared pure business concepts | Import app/features/shared or external packages without approval | Target; not created |
| `frontend/tests` | Offline component, routing and architecture regression tests | Become production dependencies or live under `src` | Implemented candidate |

Server Components are the default. Interactive shell and active navigation are
client boundaries; server route children pass through composition. The workspace
layout owns the shell; the root owns HTML, metadata and styles. Semantic CSS
tokens centralize background, surface, text, border and focus colors. ADR-015 is Accepted (2026-12-26) and enforced in CI.

## 5. Dependency rules

### System and backend boundaries

1. `frontend/` talks only to the backend over REST. It never calls GitHub directly and never holds a long-lived GitHub token.
2. `github/` is the only module that touches the GitHub API, so rate limiting and the allowlist apply uniformly.
3. `strip_payload()` runs **before** any DB write and **before** any log line (invariants I-01…I-03, I-11).
4. Every business query filters by `tenant_id` resolved from session/URL — never a client-supplied tenant.
5. `rules/` receives facts and never accesses the DB; `ai/` receives audited facts only and never touches the DB or GitHub.
6. No microservices, no queue besides Redis/ARQ (ADR-001).

### Frontend module boundaries

`app -> features/domain/shared`; `features -> domain/shared`. Every production
TS/TSX file under `src` belongs to exactly one of `app`, `features`, `domain` or
`shared`, including files without imports. Unknown roots are rejected. Shared
cannot import upward; features cannot import app or private cross-feature code.
Domain may depend on local domain modules but may not import app, features or
shared. Domain external packages, including Node.js runtime modules, are denied
by default with no approved exceptions. A future exception requires a real
consumer, documented rationale, approval and a rule update. Cross-feature
public interfaces likewise require review.

Tests live under `frontend/tests`, outside production `src`. Tests may import
production modules; production cannot import tests, mocks or fixtures. Test or
fixture source inside `src` is rejected. ESLint checks lexical relative and
`@/` alias references for layer direction, approved roots and forbidden paths.
References to a layer directory remain valid when TypeScript resolves an owned
`index.ts` module. The graph verifier checks actual resolved canonical local
targets for ownership and source containment, rejects unresolved, out-of-root
and test dependencies, and detects cycles.

Static imports, re-exports, literal dynamic imports, direct `require` calls,
conventional type-only imports/re-exports and TypeScript import type expressions
are covered. Computed specifiers (including template literals) are rejected,
not evaluated; absolute paths and file URLs are forbidden. `import/no-cycle`
provides another lint check. The same graph verifier runs on production source
and isolated acyclic/cyclic test graphs. Local CSS references are
containment-checked leaves; CSS-internal imports, installed package internals
and custom loaders are outside the TypeScript graph. New loader forms require
policy and test updates. These static checks do not provide runtime isolation.
No business contracts or API adapters are added.

## 6. Main data flow

The workspace pages call the backend REST API with session cookies; the tenant
slug comes from `/api/v1/me`, never from the URL or client input. The route
group is a UI composition boundary, not the authorization boundary: FastAPI
resolves the session and tenant for every business request. Metrics, rule
evaluation and narration remain backend responsibilities; the frontend only
renders responses and consent actions.

```text
GitHub webhook --> verify signature --> dedupe delivery_id --> queue
Backfill (cursor) --> GitHub client (rate budget, ETag) --+
                                                          v
                                            normalize + allowlist strip
                                                          v
                                            PostgreSQL (filtered metadata)
                                                          v
                                   metrics snapshot --> rule engine --> findings
                                                          v
                                   dashboard / weekly summary (LLM narrates only)
```

Per-flow detail in [`sequences.md`](sequences.md). Data boundaries in [`data-model.md`](data-model.md).

## 7. Deploy & CI

- **Online production:** Coolify runs `compose.coolify.yml`, pulling prebuilt GHCR images (`sha-<7>`) with Traefik HTTPS routing to internal ports 3000/8000 (no host port bindings).
- **Offline self-hosted:** `compose.release.yml` runs prebuilt multi-arch GHCR images on Windows, macOS, and Linux.
- **Local dev:** Docker Compose (`compose.yml`).
- **CI (`.github/workflows/ci.yml`):** 6-job pipeline ending in the required aggregator **`CI Gate`** (paired with **`Security Gate`** in `.github/workflows/security.yml`):
  1. `lint-and-types` — governance presence, Ruff lint, mypy, frontend lint/typecheck/format.
  2. `backend-tests` — PostgreSQL 16 + Redis 7 services, Alembic upgrade/downgrade round-trip & drift check, offline privacy/allowlist tests, real Redis+PG integration (`0 skipped` enforced), `pytest --cov=app --cov-fail-under=85`.
  3. `frontend-tests` — `npm ci`, offline Vitest tests, production build.
  4. `frontend-ui` — `npm ci`, Playwright Chromium, production build, browser and axe checks (`npm run test:ui`) on the standalone build with synthetic API data.
  5. `docker-fullstack-smoke` — `scripts/ci/verify_compose_env.py`, full `docker compose up -d --build`, `scripts/ci/docker_smoke.py`.
  6. `ci-gate` (`CI Gate`) — fails if any upstream job fails, cancels, or skips.
- Tests run offline from `backend/tests/fixtures/` + `httpx.MockTransport`; CI makes no external calls.

Frontend checks include lint, typecheck, formatting, offline Vitest tests and
production build after lockfile installation. Tooling uses Tailwind 3/PostCSS,
Lucide, Prettier, Vitest 4 with Vite 6 (Node 20 and existing Node typings
compatibility), jsdom and Testing Library. Next.js and eslint-config-next remain
exactly 16.4.6. The web image prefers runtime `API_ORIGIN` (rendered into
`<meta name="gpc-api-origin">` and injected by `compose.coolify.yml`), falling
back to `NEXT_PUBLIC_API_ORIGIN` (build arg in local `compose.yml`), then
`NEXT_PUBLIC_FINDINGS_API_ORIGIN`, then `http://localhost:8000`; keep
`CORS_ORIGINS` aligned with the web origin. Local component tests do not prove
native browser focus or responsive behavior; final browser/Docker runtime
acceptance remains a manual step. Local checks and GitHub Actions are separate
evidence; CI runs on main pushes and pull requests.

## 8. Known deviations: design vs repo

| Item | Contract/guide | Current repo | Resolution |
|---|---|---|---|
| Table names | `repos`, `reviews` | `repositories`, `pr_reviews` | Keep code; mapping in data-model |
| HTTP mock | Guide says respx | `httpx.MockTransport` | Keep current |
| LLM enabled | Optional real model | Default `LLM_ENABLED=false`; template + MockProvider unless the operator enables it with a real key, including OpenRouter free models with a reasoning cap | Intentional, documented in `docs/04-quality/llm-eval-results.md` |
| Next.js / React | Baseline pins | Next.js 16.4.6 with React 18 (deprecation warning) | Keep baseline; upgrade separately |

Remaining limitations: the live GitHub App install needs the manual App setting
plus a browser run; the Docker Compose end-to-end demo needs Docker Desktop
running locally; offline tests never call GitHub or a real LLM.
