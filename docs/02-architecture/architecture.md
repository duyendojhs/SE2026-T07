# Architecture — GitHub Project Coach (SE2026-T07)

**Status:** in-repo architecture document. Frontend implementation describes this revision; backend status retains its historical S0/S1 snapshot. Future modules are explicitly marked as targets, not implemented capabilities.
**Related:** [`data-model.md`](data-model.md) · [`sequences.md`](sequences.md) · [`../01-requirements/use-cases.md`](../01-requirements/use-cases.md) · [`../adr/`](../adr/README.md) · [`../BUILD-CONTRACT.md`](../BUILD-CONTRACT.md)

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
    FE[frontend/ - Next.js 16.4.5 App Router<br/>TypeScript - Tailwind]
  end
  subgraph MONOLITH[Backend modular monolith - FastAPI]
    API2[api/<br/>REST endpoints]
    AUTH[auth/<br/>OAuth - session - tenant]
    GHc[github/<br/>client - rate limit - allowlist]
    ING[ingestion/<br/>backfill - webhook - normalizer]
    AUD[audit/<br/>hash chain - verify]
    FUT[metrics/ contributions/ rules/ ai/<br/>S2-S3 - not yet present]
  end
  FE -->|REST| API2
  API2 --> AUTH
  API2 --> ING
  AUTH --> GHc
  ING --> GHc
  ING -. "S2: facts" .-> FUT
  FUT -. "findings" .-> API2
  API2 --> AUD
  API2 --> DB2[(PostgreSQL)]
  ING --> DB2
```

## 3. Current state vs target

Frontend entries describe the implementation in this revision, not a claim that
the candidate has merged into main. Backend entries retain their existing
historical status; implementation evidence is maintained on the relevant issues.

| Area | Documented implementation | Target | Location |
|---|---|---|---|
| API (`/health`, `/ready`, `/api/v1/...`) | Present (S1) | Findings/metrics/contribution endpoints (S2) | `backend/app/api/` |
| OAuth auth + session + tenant resolution | Present (S1) | Keep boundaries | `backend/app/auth/` |
| GitHub client: rate limit, retry, allowlist, ETag | Present | GraphQL `pr_files` only if readiness map needs it (S3, conditional) | `backend/app/github/` |
| Ingestion: 90-day backfill, webhook, normalizer + strip | Present (S1) | Add PR-filtering from issues endpoint + test (FR-05 remainder) | `backend/app/ingestion/` |
| Audit hash chain + verify API | Present (S1) | Canonical JSON + checkpoint anchored outside DB (before S5) | `backend/app/audit/` |
| Schema + migration `3ffc12e866fb_initial_s1` | Present (S1) | `findings.deleted_at` (S4a), `pr_files` (S3 if needed) | `backend/app/models.py`, `backend/alembic/` |
| Metrics / contributions / rules | **No directories yet** | `[PLANNED]` per sprint; never created empty ahead of time | — |
| AI narration + fallback | **Not present** | `[PLANNED]` S3, mock by default | — |
| Frontend foundation | Implemented candidate: shell, navigation, enforced boundaries and offline tests; static checks verified | Business screens planned S3; final-revision browser and Docker runtime acceptance pending | `frontend/src/`, `frontend/tests/` |
| ARQ worker service in compose | No worker service | Add in S2 when webhooks process async for real | `compose.yml` |
| Web service in compose | Frontend Dockerfile and web service present | Maintain image build and runtime acceptance | `compose.yml`, `frontend/` |

## 4. Components and responsibilities

### 4.1. Backend modules

| Module | Responsibility | Must not | Status |
|---|---|---|---|
| `api/` | REST endpoints, validation | Heavy business logic | Partial |
| `auth/` | OAuth, session, RBAC, tenant resolution | Business GitHub API calls | Present |
| `github/` | Client, per-installation token, rate limit, retry, field allowlist | Compute metrics | Present |
| `ingestion/` | Backfill, webhook, normalize, idempotency | Decide rules | Present |
| `metrics/` | Team metrics, censoring, `n` reporting | Call the LLM | Planned (S2) |
| `contributions/` | Person x activity counts, symmetric display | Scores, ranking, composite indices | Planned (S2) |
| `rules/` | YAML DSL, evaluator, registry, evidence | Touch the DB directly (receives facts) | Planned (S2) |
| `ai/` | Prompt, grounding, citation, validator, mock, fallback | Compute numbers, rank findings | Planned (S3) |
| `audit/` | Append-only hash chain, verify | Allow edit/delete | Present |
| `graph/`, `coaching/`, `pulse/`, `simulation/`, `exports/` | S4–S5 extensions | — (see traceability) | Planned |

### 4.2. Frontend modules

| Module | Responsibility | Must not | Status |
|---|---|---|---|
| `src/app` | Single App Router, document/workspace layouts and composition | Own business logic or imply authentication | Implemented candidate |
| `src/shared` | Consumed shell/UI components and navigation | Import app/features/domain or own business fetching | Implemented candidate |
| `src/features` | Future feature UI, behavior and feature-specific access | Import app or private cross-feature implementations | Target; not created |
| `src/domain` | Future shared pure business concepts and local domain logic | Import app/features/shared or external packages without approval | Target; not created |
| `frontend/tests` | Offline component, routing and architecture regression tests | Become production dependencies or live under `src` | Implemented candidate |

Server Components are the default. Interactive shell and active navigation are
client boundaries; server route children pass through composition. The workspace
layout owns the shell; the root owns HTML, metadata and styles. Semantic CSS
tokens centralize background, surface, text, border and focus colors. ADR-015
remains Proposed with candidate implementation authorized for review.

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

The Foundation candidate does not call APIs or implement authentication. The
workspace route group composes UI only and is not an authentication boundary.
Future feature issues own backend contract integration; metrics, rule evaluation
and narration remain backend responsibilities.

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

- Demo: Docker Compose (`compose.yml`); public deploy (Fly.io/Render) later — not implemented.
- CI (`.github/workflows/ci.yml`): governance audit (core files exist) · backend Ruff/mypy/Alembic/pytest (PostgreSQL service, offline) · frontend `npm ci` + build · compose config check.
- Tests run offline from `backend/tests/fixtures/` + `httpx.MockTransport`; CI makes no external calls.

Frontend checks now include lint, typecheck, formatting, offline Vitest tests and
production build after lockfile installation. Existing backend gates are retained.
Tooling uses Tailwind 3/PostCSS, Lucide, Prettier, Vitest 4 with Vite 6 (Node 20
and existing Node typings compatibility), jsdom and Testing Library. Next.js and
eslint-config-next remain exactly 16.4.5. The frontend-only Docker context stays
unchanged. Foundation requires no environment variables or API configuration.
Local component tests do not prove native browser focus or responsive behavior.
Final-revision Docker image/runtime verification and real-browser keyboard,
modal focus and responsive acceptance remain pending. Compose configuration
checks and production builds do not replace runtime checks. Record
revision-specific results and environment limitations on Issue #136. Local
checks and GitHub Actions are separate evidence; CI runs on main pushes and
pull requests.

## 8. Known deviations: design vs repo

| Item | Contract/guide | Current repo | Resolution |
|---|---|---|---|
| Table names | `repos`, `reviews` | `repositories`, `pr_reviews` | Keep code; mapping in data-model |
| Worker service | ARQ worker in compose | Not present | Add in S2 |
| `pr_files` | Table for module graph | Not present | Add in S3 only if FR-26 needs it |
| `findings.deleted_at` | Soft delete | No column yet | Migration in S4a |
| HTTP mock | Guide says respx | `httpx.MockTransport` | Keep current |

Foundation limitations: Guide references remain in frozen documents. Existing
backend status tables predate current implementation; their modernization is
outside #136. React 18 emits a Next.js deprecation warning but remains unchanged
under the baseline constraint.
