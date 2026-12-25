<div align="center">

<img src="docs/images/logo.svg" alt="GitHub Project Coach logo" width="96" height="96" />

<h1>GitHub Project Coach</h1>

<p><strong>Privacy-first, non-punitive GitHub engineering coach for student teams — zero-code retention, deterministic explainable rules, and tamper-evident audit hash chains.</strong></p>

<p>
  <a href="https://github.com/duyendojhs/SE2026-T07/actions/workflows/ci.yml"><img src="https://img.shields.io/github/actions/workflow/status/duyendojhs/SE2026-T07/ci.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white&label=CI" alt="CI" /></a>
  <a href="https://github.com/duyendojhs/SE2026-T07/actions/workflows/security.yml"><img src="https://img.shields.io/github/actions/workflow/status/duyendojhs/SE2026-T07/security.yml?branch=main&style=for-the-badge&logo=githubactions&logoColor=white&label=Security" alt="Security" /></a>
  <a href="https://github.com/duyendojhs/SE2026-T07/releases/tag/v1.2.0"><img src="https://img.shields.io/badge/Release-v1.2.0-2563eb?style=for-the-badge&logo=github&logoColor=white" alt="Release v1.2.0" /></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-0f766e?style=for-the-badge" alt="License: MIT" /></a>
  <a href="PRIVACY.md"><img src="https://img.shields.io/badge/Privacy-Zero--Code%20Retention-1e293b?style=for-the-badge" alt="Zero-Code Retention" /></a>
</p>

<p>
  <img src="https://img.shields.io/badge/Python-3.12+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python 3.12+" />
  <img src="https://img.shields.io/badge/FastAPI-0.115+-009688?style=for-the-badge&logo=fastapi&logoColor=white" alt="FastAPI" />
  <img src="https://img.shields.io/badge/Next.js-16.4.6-000000?style=for-the-badge&logo=nextdotjs&logoColor=white" alt="Next.js 16.4.6" />
  <img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL 16" />
  <img src="https://img.shields.io/badge/Redis-7-DC382D?style=for-the-badge&logo=redis&logoColor=white" alt="Redis 7" />
  <img src="https://img.shields.io/badge/Docker-Compose-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker" />
</p>

<p>
  <a href="https://ghcoach.duyendo.id.vn"><strong>Live Demo</strong></a> &middot;
  <a href="https://ghcoach-api.duyendo.id.vn/health"><strong>API Health</strong></a> &middot;
  <a href="#quick-start"><strong>Quick Start</strong></a> &middot;
  <a href="#system-architecture"><strong>Architecture</strong></a> &middot;
  <a href="PRIVACY.md"><strong>Privacy Contract</strong></a> &middot;
  <a href="#documentation-hub"><strong>Docs Hub</strong></a> &middot;
  <a href="https://github.com/duyendojhs/SE2026-T07/releases"><strong>Releases</strong></a>
</p>

<kbd><img src="docs/images/demo-overview.png" alt="GitHub Project Coach Overview Dashboard" width="100%" /></kbd>

</div>

> [!IMPORTANT]
> **Zero-Code Retention & Non-Punitive Ethics Contract ([`PRIVACY.md`](PRIVACY.md) · [`ADR-003`](docs/adr/ADR-003-metadata-only.md) · [`ADR-009`](docs/adr/ADR-009-no-individual-score.md) · [`ADR-013`](docs/adr/ADR-013-consent-and-ai-flag.md))**
> - **Zero source code stored:** Never clones repos or stores diffs, patches, blobs, issue/PR bodies, commit bodies, or comment bodies. Allowlist filters drop forbidden content keys before persistence or logging.
> - **No individual grading or ranking:** Findings are team-, repo-, or module-scoped. Contribution views sort alphabetically by login with no total column, score, or leaderboard.
> - **Opt-in consent & unanimous AI gate:** Every member controls 4 opt-in scopes (`ingestion`, `contribution_map`, `ai_signal`, `pulse`). Workspace AI annotations require **unanimous** active consent — a single withdrawal clears stored flags immediately.
> - **Deterministic-first AI:** `LLM_ENABLED=false` by default. When enabled, the LLM only narrates code-computed facts with `[F#]` citations and falls back to a deterministic template on any provider or validator failure.

## Why GitHub Project Coach?

| Dimension | Traditional Surveillance Metrics | GitHub Project Coach (`SE2026-T07`) |
|---|---|---|
| **Data Stored** | Cloned repos, full diffs, PR/comment text, raw commit bodies | Allowlisted collaboration metadata only (timestamps, states, labels, file path + churn counts) |
| **Evaluation Model** | Per-developer scores, leaderboards, automated grading signals | Team-level bottleneck coaching, symmetric score-free contribution map, working agreements |
| **AI Grounding** | Unconstrained LLM summaries over raw text; silent hallucinations | Code-computed facts with strict `[F#]` citations, refusal on missing data, deterministic template fallback |
| **Auditability** | Opaque server logs; no proof of what was read or purged | Per-tenant append-only SHA-256 hash chain + external checkpoint anchor, verifiable in-app (`/transparency`) |
| **Failure Modes** | Silent data leaks, partial writes, or punitive false positives | Fail-closed production guards (`DEMO_MODE` blocked in prod), atomic sync fencing, inline fallback if Redis drops |

## Product Tour

<sub><em>Public landing captured live from <code>ghcoach.duyendo.id.vn</code>. Authenticated workspace views below are rendered from deterministic synthetic fixtures (<code>frontend/e2e/fixtures/</code>) — zero real student PII.</em></sub>

<table>
  <tr>
    <td width="50%" align="center">
      <kbd><img src="docs/images/demo-landing.png" alt="GitHub Project Coach Landing Page" width="100%" /></kbd><br />
      <strong>Landing &amp; Privacy-First Entry</strong><br />
      <sub>Live GitHub App OAuth sign-in on <code>ghcoach.duyendo.id.vn</code> (local <code>DEMO_MODE=true</code> adds one-click sandbox entry).</sub>
    </td>
    <td width="50%" align="center">
      <kbd><img src="docs/images/demo-progress.png" alt="Progress, Burn-up, Forecast and Repo Replay" width="100%" /></kbd><br />
      <strong>Progress, Forecast &amp; Repo Replay (<code>/progress</code>)</strong><br />
      <sub>4-week throughput, milestone P50–P80 forecasts, 8-week timeline replay, and Markdown export.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" align="center">
      <kbd><img src="docs/images/demo-collaboration.png" alt="Collaboration Graph and Module Readiness" width="100%" /></kbd><br />
      <strong>Collaboration Graph &amp; Readiness (<code>/collaboration-graph</code>)</strong><br />
      <sub>Review network concentration (HHI) and module bus-factor coverage without individual scores.</sub>
    </td>
    <td width="50%" align="center">
      <kbd><img src="docs/images/demo-transparency.png" alt="Tamper-Evident Audit Hash Chain Verification" width="100%" /></kbd><br />
      <strong>Audit Hash Chain &amp; Privacy (<code>/transparency</code>)</strong><br />
      <sub>Live SHA-256 chain verification, checkpoint anchor proof, and consent/purge audit history.</sub>
    </td>
  </tr>
</table>

## Core Capabilities (`FR-01`–`FR-28`)

Full module, test, and acceptance mapping lives in [`docs/traceability.md`](docs/traceability.md) and [`docs/adr/`](docs/adr/README.md).

| Domain | Requirements | Capabilities | Key ADRs |
|---|---|---|---|
| **Auth & Ingestion** | `FR-01`–`FR-05`, `FR-12`, `FR-28` | GitHub OAuth + verified App installation ownership, resumable 150-day backfill, HMAC-verified idempotent webhooks, rate-limit backoff, PR-from-issue filtering, issue closer attribution (`closed_by_login`), atomic sync fencing | [`ADR-002`](docs/adr/ADR-002-multi-tenant.md), [`ADR-003`](docs/adr/ADR-003-metadata-only.md) |
| **Metrics & Rules** | `FR-06`–`FR-09`, `FR-13`, `FR-18`, `FR-24`, `FR-25` | Team KPIs & overview dashboard, YAML DSL rule engine (stale issues/PRs, WIP limit, review concentration/latency/depth, module coverage risk), offline mocks, 65-team synthetic regression benchmark | [`ADR-004`](docs/adr/ADR-004-rule-dsl.md), [`ADR-010`](docs/adr/ADR-010-level5-evidence.md) |
| **Coaching & Forecast** | `FR-14`, `FR-15`, `FR-17`, `FR-20`, `FR-22`, `FR-23`, `FR-27` | Agreement-aware rule thresholds, 21-day intervention ledger, stdlib `heapq` DES `<=24h` review simulator + backtest, pseudonymous weekly pulse (`n>=3` floor) & Perception Gap, P50–P80 milestone forecast, Repo Replay, Markdown export | [`ADR-007`](docs/adr/ADR-007-simulator-des.md), [`ADR-011`](docs/adr/ADR-011-pulse-pseudonymous.md) |
| **Collaboration Views** | `FR-16`, `FR-16b`, `FR-26` | Symmetric score-free contribution map (alphabetical by login, no totals/rankings), collaboration review graph, module × member readiness coverage | [`ADR-009`](docs/adr/ADR-009-no-individual-score.md) |
| **Grounded AI** | `FR-10`, `FR-21` | Cited weekly summaries over allowlisted facts (deterministic template default, opt-in LLM with validator fallback) and EN/VI Facts Q&A with missing-data refusal | [`ADR-005`](docs/adr/ADR-005-llm-narrates.md) |
| **Governance & Audit** | `FR-11`, `FR-19` | 4-scope opt-in consent management, 24h personal-data purge pipeline, daily retention sweep, append-only SHA-256 audit chain with external checkpoint anchor, static `/privacy` parity | [`ADR-008`](docs/adr/ADR-008-audit-hash-chain.md), [`ADR-012`](docs/adr/ADR-012-audit-archive.md), [`ADR-013`](docs/adr/ADR-013-consent-and-ai-flag.md) |

## System Architecture

```mermaid
flowchart LR
    GH["GitHub App & Webhooks"]
    API["FastAPI API & ARQ Worker (Zero-Code Stripper)"]
    PG["PostgreSQL 16 (Tenant-Scoped Metadata)"]
    AUD["Audit Hash Chain & Checkpoint Anchor"]
    RD["Redis 7 (ARQ Queue, Cache, LLM Budget)"]
    ENG["Deterministic Rules, DES Simulator & Grounded AI"]
    WEB["Next.js 16.4.6 Dashboard"]

    GH -->|"HMAC Webhooks & Backfill"| API
    API -->|"Allowlisted Metadata"| PG
    API -->|"Append-Only Events"| AUD
    API <-->|"Jobs & Cache"| RD
    PG -->|"Tenant Facts"| ENG
    RD -->|"Budget & Cache"| ENG
    ENG -->|"Cited REST API"| WEB
    AUD -->|"Hash Verify"| WEB
```

Detailed C4 diagrams, module dependency rules, and Alembic schema (`c1d2e3f4a5b6`) live in [`docs/02-architecture/architecture.md`](docs/02-architecture/architecture.md), [`docs/02-architecture/data-model.md`](docs/02-architecture/data-model.md), and [`docs/02-architecture/sequences.md`](docs/02-architecture/sequences.md).

## Quick Start

> [!TIP]
> **1-Command Offline Sandbox (`DEMO_MODE=true`)** — Lecturers and evaluators can launch the full stack with zero GitHub App credentials or local Python/Node installation. `compose.release.yml` pulls multi-arch GHCR images (`linux/amd64`, `linux/arm64`) with `DEMO_MODE=true` by default, seeding a purely synthetic workspace (`demo-team`). `DEMO_MODE=true` fails closed when `APP_ENV=production`.

### 1. Live Production

- **Web App:** [`https://ghcoach.duyendo.id.vn`](https://ghcoach.duyendo.id.vn)
- **API Health:** [`https://ghcoach-api.duyendo.id.vn/health`](https://ghcoach-api.duyendo.id.vn/health)
- Deployed on Coolify via [`compose.coolify.yml`](compose.coolify.yml) with immutable GHCR images and runtime `API_ORIGIN`.

### 2. Mode A — 1-Command Offline Sandbox (`DEMO_MODE=true`)

```bash
docker compose -f compose.release.yml up -d
```

Open `http://localhost:3000` and click **Enter Demo Workspace (Synthetic Data)**. Seeds 150-day synthetic history, findings, forecasts, working agreement, measured 21-day intervention, pulse responses, and a verifiable audit chain. Stop with `docker compose -f compose.release.yml down`.

### 3. Mode B — Self-Hosted Live GitHub App (`DEMO_MODE=false`)

```bash
cp .env.example .env   # sets DEMO_MODE=false; fill GitHub App credentials
docker compose -f compose.release.yml up -d
```

To build locally from source instead of pulling GHCR images, run `docker compose up -d --build` (uses [`compose.yml`](compose.yml)). See [`.env.example`](.env.example) for all settings and [`deploy/coolify-runbook.md`](deploy/coolify-runbook.md) for production deployment and 3-2-1 backups.

<details>
<summary><strong>Contributor Local Development &amp; Verification (Backend, Frontend, Playwright E2E)</strong></summary>

#### Full-stack local verification (mirrors CI)

```bash
./scripts/verify.sh          # Linux / macOS
```

```powershell
.\scripts\verify.ps1         # Windows
```

#### Backend (Python 3.12+)

```bash
cd backend
python -m pip install -e ".[dev]"
alembic upgrade head
ruff check . && ruff format --check . && mypy app && pytest
```

Without GitHub App credentials in `.env`, `/health`, `/ready`, schema migrations, unit tests, and fixture backfill still run; live install/sync endpoints return `503` rather than falling back to a PAT.

#### Frontend (Node.js 20) &amp; Playwright Browser Tests

```bash
cd frontend
npm ci
npm run dev                  # http://localhost:3000
```

Verification and Chromium E2E (runs against standalone build with synthetic fixtures on `127.0.0.1:4173` / `4174`):

```bash
npm run lint && npm run typecheck && npm run format:check && npm test && npm run build
npx playwright install --only-shell chromium
npm run test:ui
```

</details>

<details>
<summary><strong>Demo Runbook, Issue Title Undo &amp; Troubleshooting</strong></summary>

#### Live GitHub App login &amp; sync flow

1. Start the stack (`docker compose up -d --build` or `docker compose -f compose.release.yml up -d`) and verify `docker compose ps` reports `backend` and `web` healthy.
2. Authorize via `http://localhost:8000/api/v1/auth/github/login` and check `http://localhost:8000/api/v1/me`.
3. Install the App via `http://localhost:8000/api/v1/auth/github/install` on a target repository.
4. Open `http://localhost:3000`, find the repository under **Repository sync status**, and click **Sync now** (`owner` / `member`).
5. Verify the audit chain at `GET /api/v1/tenants/{slug}/audit/verify` or in `/transparency`.

#### Local issue title undo

Sync responses include `issue_title_undo_handles` (`issue_id`, `issue_number`, `sync_id`). An `owner` or `member` can call `POST /api/v1/tenants/{slug}/repos/{repo_id}/issues/{issue_id}/title/undo?sync_id={sync_id}` to restore one previous title locally and record an audit entry (never writes to GitHub; retry returns `already_undone`; subsequent title change invalidates the handle with `409`).

#### Local webhooks &amp; troubleshooting

- **Local webhooks:** Forward deliveries via smee.io (`smee-client --url <channel> --target http://localhost:8000/api/v1/webhooks/github`).
- **`503` on login/install/sync:** Required GitHub App variables are missing in `.env`.
- **`401` on webhook delivery:** App webhook secret does not match `GITHUB_WEBHOOK_SECRET`.
- **Worker / Redis issues:** Inspect `docker compose logs worker`; webhook intake falls back to inline processing when Redis is unreachable.
- **Custom local API origin:** Set `NEXT_PUBLIC_API_ORIGIN` and `CORS_ORIGINS` in `.env` before rebuilding `compose.yml`.

</details>

<details>
<summary><strong>REST API Endpoint Reference</strong></summary>

```text
GET  /health
GET  /ready
GET  /api/v1/auth/mode
POST /api/v1/auth/demo
GET  /api/v1/auth/github/login
GET  /api/v1/auth/github/install
GET  /api/v1/auth/github/install/callback
POST /api/v1/auth/logout
GET  /api/v1/me
GET  /api/v1/tenants/{slug}/repos
POST /api/v1/tenants/{slug}/repos/{repo_id}/sync
POST /api/v1/tenants/{slug}/repos/{repo_id}/issues/{issue_id}/title/undo
GET  /api/v1/tenants/{slug}/dashboard
GET  /api/v1/tenants/{slug}/progress
GET  /api/v1/tenants/{slug}/findings
GET  /api/v1/tenants/{slug}/findings/{finding_id}
POST /api/v1/tenants/{slug}/findings/{finding_id}/acknowledge
GET  /api/v1/tenants/{slug}/contribution-map
GET  /api/v1/tenants/{slug}/collaboration-graph
GET  /api/v1/tenants/{slug}/readiness-map
GET  /api/v1/tenants/{slug}/weekly-summary
POST /api/v1/tenants/{slug}/ask
GET  /api/v1/tenants/{slug}/exports/progress.md
GET  /api/v1/tenants/{slug}/simulator/review-24h
GET  /api/v1/tenants/{slug}/me/consents
POST /api/v1/tenants/{slug}/me/consents
POST /api/v1/tenants/{slug}/me/consents/{scope}/withdraw
POST /api/v1/tenants/{slug}/agreements
GET  /api/v1/tenants/{slug}/agreements
POST /api/v1/tenants/{slug}/interventions
GET  /api/v1/tenants/{slug}/interventions/{intervention_id}/effect
POST /api/v1/tenants/{slug}/pulse/responses
GET  /api/v1/tenants/{slug}/pulse/aggregate
GET  /api/v1/tenants/{slug}/pulse/perception-gap
GET  /api/v1/tenants/{slug}/audit
GET  /api/v1/tenants/{slug}/audit/verify
POST /api/v1/webhooks/github
```

</details>

## Verified Engineering Evidence (`v1.2.0`)

| Area | Verified Metric (`v1.2.0`) | Evidence / Source |
|---|---|---|
| **Live Production** | Release `v1.2.0` (`main`) live at [`ghcoach.duyendo.id.vn`](https://ghcoach.duyendo.id.vn); immutable CD chain (`CI Gate` → `Release` → `Deploy`) | [`docs/HANDOFF.md`](docs/HANDOFF.md) · [`deploy/coolify-runbook.md`](deploy/coolify-runbook.md) |
| **Test & Accessibility Suites** | Backend `~93%` coverage (`85%` CI floor); Frontend `44` test files / `901` Vitest passes; Playwright + `@axe-core/playwright` WCAG 2.1 AA at `390×844` & `1366×768` | [`ACCESSIBILITY.md`](ACCESSIBILITY.md) · [`.github/workflows/ci.yml`](.github/workflows/ci.yml) |
| **Rule Regression Benchmark** | `65` synthetic teams (56 archetypes + 9 edge/borderline controls); `min F1 = 0.941` (nightly floor `0.90`); `0` false negatives | [`docs/04-quality/benchmark-results.md`](docs/04-quality/benchmark-results.md) · [`benchmark/README.md`](benchmark/README.md) |
| **Real-Model LLM Eval** | `20/20` passed (`z-ai/glm-5.3:free`): `faithfulness = 1.000`, `citation = 1.000`, `refusal = 1.000`; `LLM_ENABLED=false` safe default | [`docs/04-quality/llm-eval-results.md`](docs/04-quality/llm-eval-results.md) |
| **150-Day Live Field Sync** | `duyendojhs/SE2026-T07`: `113` issues, `185` PRs (`154` merged), `210` reviews, `673` commits, `1,387` PR files; `3,194+` live verified audit entries (`1,704` at Dec 24 snapshot) with external checkpoint anchor | [`docs/field-study.md`](docs/field-study.md) |
| **Governance & Health** | `15/15` ADRs `Accepted`; GitHub Community Standards `100%`; `0` open issues; Gitleaks, CodeQL, Trivy, Bandit, `pip-audit`, `npm audit` active | [`docs/adr/README.md`](docs/adr/README.md) · [`SECURITY.md`](SECURITY.md) |

## Documentation Hub

| Category | Documents |
|---|---|
| **Governance & Policies** | [`PRIVACY.md`](PRIVACY.md) · [`SECURITY.md`](SECURITY.md) · [`CONTRIBUTING.md`](CONTRIBUTING.md) · [`ACCESSIBILITY.md`](ACCESSIBILITY.md) · [`CODE_OF_CONDUCT.md`](CODE_OF_CONDUCT.md) |
| **Requirements & Traceability** | [`docs/01-requirements/product-brief.md`](docs/01-requirements/product-brief.md) · [`docs/01-requirements/mvp-acceptance.md`](docs/01-requirements/mvp-acceptance.md) · [`docs/01-requirements/use-cases.md`](docs/01-requirements/use-cases.md) · [`docs/traceability.md`](docs/traceability.md) |
| **Architecture & Decisions** | [`docs/02-architecture/architecture.md`](docs/02-architecture/architecture.md) · [`docs/02-architecture/data-model.md`](docs/02-architecture/data-model.md) · [`docs/02-architecture/sequences.md`](docs/02-architecture/sequences.md) · [`docs/adr/README.md`](docs/adr/README.md) · [`docs/BUILD-CONTRACT.md`](docs/BUILD-CONTRACT.md) |
| **Operations & Quality** | [`docs/HANDOFF.md`](docs/HANDOFF.md) · [`deploy/coolify-runbook.md`](deploy/coolify-runbook.md) · [`docs/field-study.md`](docs/field-study.md) · [`docs/04-quality/benchmark-results.md`](docs/04-quality/benchmark-results.md) · [`docs/04-quality/llm-eval-results.md`](docs/04-quality/llm-eval-results.md) · [`AGENTS.md`](AGENTS.md) |

## Team Entropy (`SE2026-T07`)

| Member | GitHub | Role & Ownership |
|---|---|---|
| **Do Minh Duyen** | [`@duyendojhs`](https://github.com/duyendojhs) | Team Lead — System Architecture & GitHub Data Ingestion |
| **Ban Khanh Duy** | [`@Hatou1`](https://github.com/Hatou1) | Analytics, Explainable Rule Engine & LLM Pipeline |
| **Truong The Anh** | [`@theanh-28`](https://github.com/theanh-28) | Frontend Engineering & Data Visualization |
| **Hoang Khanh An** | [`@AnHoang15`](https://github.com/AnHoang15) | QA Engineering, Security Compliance & DevOps |

## License

MIT — see [`LICENSE`](LICENSE). Copyright (c) 2026 SE2026-T07 — Entropy.
