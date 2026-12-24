# GitHub Project Coach (SE2026-T07)

[![CI](https://github.com/duyendojhs/SE2026-T07/actions/workflows/ci.yml/badge.svg)](https://github.com/duyendojhs/SE2026-T07/actions/workflows/ci.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)

An AI-augmented engineering analytics platform designed to detect student collaboration bottlenecks, monitor project velocity, and generate weekly progress summaries using explainable rules and metadata telemetry.

## Team Entropy

- **Do Minh Duyen** (Lead) — System Architecture & GitHub Data Ingestion
- **Ban Khanh Duy** — Analytics, Explainable Rule Engine & LLM Pipeline
- **Truong The Anh** — Frontend Engineering & Data Visualization
- **Hoang Khanh An** — QA Engineering, Security Compliance & DevOps

## Repository Structure

- `backend/` — FastAPI services, rate-limited GitHub client, rule engine, and audit logs.
- `frontend/` — Next.js 16.4.5 App Router workspace (pinned in `frontend/package.json`).
- `docs/` — build contract, handoff summary, requirements, architecture, ADRs, and traceability (see Documentation below).
- `AGENTS.md` — root AI agent guidelines (`.ai/AGENTS.md` redirects here).

## Quick Start

### 1. Live Online Production

- Web: `https://ghcoach.duyendo.id.vn`
- API: `https://ghcoach-api.duyendo.id.vn/health`
- Deployed via Coolify using `compose.coolify.yml`.

### 2. Offline / Self-Hosted (Dual-Mode — Windows / macOS / Linux)

Runs prebuilt multi-arch GHCR images (`linux/amd64`, `linux/arm64`) with no local Python or Node.js installation:

- **Mode A — Zero-Config Offline Sandbox (`DEMO_MODE=true`, default without `.env`):**

```bash
docker compose -f compose.release.yml up -d
```

Open `http://localhost:3000` and click **Enter Demo Workspace (Synthetic Data)**. Seeds a purely fictional tenant (`demo-team`) with pre-seeded consents, 150-day synthetic history, findings, forecasts, working agreement, measured 21-day intervention, pulse responses, and a verifiable audit hash chain. Never uses real student or repository data.

- **Mode B — Self-Hosted Real Data (`DEMO_MODE=false` + GitHub App `.env`):**

```bash
cp .env.example .env   # sets DEMO_MODE=false; fill GitHub App credentials
docker compose -f compose.release.yml up -d
```

Uses the same strict GitHub OAuth, per-member opt-in consents, and `BACKFILL_DAYS=150` as online production, with zero demo data seeded (`DEMO_MODE=true` is blocked fail-closed when `APP_ENV=production`).

API health: `http://localhost:8000/health`. Latest release images (`ghcr.io/duyendojhs/se2026-t07-*`) are published by `.github/workflows/release.yml`. Online production (`compose.coolify.yml`) pulls the same immutable GHCR images on Coolify with runtime `API_ORIGIN`.

### 3. Contributor Local Dev

#### Frontend

Use Node.js 20, matching CI and Docker. Install from the lockfile:

```bash
cd frontend
npm ci
```

Start the development server (persistent process):

```bash
npm run dev
```

Run verification separately:

```bash
npm run lint
npm run typecheck
npm run format:check
npm test
npm run build
```

After a successful production build, start the production server (persistent
process) with `npm run start`. Both servers use http://localhost:3000 by default;
run one at a time or pass `-- -p 3001` to use another port.

Workspace routes (`/`, `/progress`, `/findings`, `/findings/[id]`,
`/contribution-map`, `/weekly-summary`, `/settings/consents`, `/transparency`,
`/privacy`) call the backend REST API with session cookies; the route group is a
layout boundary, not access control. Source and module rules are documented in
`docs/02-architecture/architecture.md`. Tests run offline with Vitest/jsdom;
browser responsive layout and native modal focus require separate real-browser
checks.

#### Browser tests

The Chromium suite runs against the production standalone build with synthetic
API data; no backend or environment variables are needed. From `frontend/`:

```bash
npx playwright install --only-shell chromium
npm run build
npm run test:ui
```

It starts its own server on `127.0.0.1:4173` with a fixture API origin of
`127.0.0.1:4174`. After a failure, open the report with
`npx playwright show-report`, or a trace with
`npx playwright show-trace test-results/<test-name>/trace.zip`. CI keeps both for
seven days. The `scripts/verify` scripts below do not run this suite.

#### Full-stack local verification

Run from the repository root (mirrors CI):

```bash
./scripts/verify.sh          # Linux/macOS
```

```powershell
.\scripts\verify.ps1         # Windows
```

### Backend + database (Docker Compose)

```bash
docker compose up -d --build
```

This starts PostgreSQL, Redis, the backend API, and the ARQ worker
(`worker` service) that asynchronously processes stored webhook events.
The backend entrypoint applies Alembic migrations before serving; the
worker intentionally skips migrations and starts after the backend is
healthy.

Backend health:

```text
http://localhost:8000/health
```

Stop:

```bash
docker compose down
```

## Demo runbook

Start everything (PostgreSQL, Redis, backend, worker, web):

```bash
docker compose up -d --build
docker compose ps   # backend/web should turn healthy
```

Online production (`compose.coolify.yml`) injects runtime `API_ORIGIN` into
`<meta name="gpc-api-origin">`. Local `compose.yml` passes
`NEXT_PUBLIC_API_ORIGIN` as a build arg (default `http://localhost:8000`). Set
`NEXT_PUBLIC_API_ORIGIN` in `.env` before rebuilding locally if the API runs on
another origin, and keep `CORS_ORIGINS` in sync with the web origin.

| Service | URL |
|---|---|
| Web app (dashboard, progress, findings, consents, summary, privacy, transparency) | http://localhost:3000 |
| Backend API | http://localhost:8000/health |

Login and install flow (requires the GitHub App values in `.env`, see
`.env.example`):

1. Open `http://localhost:8000/api/v1/auth/github/login` and authorize the App.
2. Verify the session at `http://localhost:8000/api/v1/me`.
3. Open `http://localhost:8000/api/v1/auth/github/install`, install the App
   on this repository only. GitHub redirects to the install callback, which
   stores the installation and repository.
4. Confirm at `GET /api/v1/tenants/se2026-t07/repos` (`sync_status: pending`),
   then open `http://localhost:3000` (`/`), find the repository under
   **Repository sync status**, and click **Sync now** (available to `owner`
   and `member` roles).

5. Re-check the repos endpoint: `sync_status` should be `ready` with
   `last_synced_at` set. Verify the audit chain at
   `GET /api/v1/tenants/se2026-t07/audit/verify`.

**Undo a synced issue title locally.** The sync response includes
`issue_title_undo_handles` with `issue_id`, `issue_number` and `sync_id` for
committed title changes. An owner or member can call
`POST /api/v1/tenants/{slug}/repos/{repo_id}/issues/{issue_id}/title/undo?sync_id={sync_id}`.
This restores one previous title and records an audit entry. It never writes
to GitHub. A retry returns `already_undone` without another audit entry.
A later title change from sync or webhook invalidates the handle (HTTP 409).
The next sync can reapply the GitHub title.

Live webhooks in local development: GitHub cannot reach `localhost`, so
point the App webhook URL at a forwarding channel (e.g. smee.io) and run
`smee-client --url <channel> --target http://localhost:8000/api/v1/webhooks/github`.
The backend verifies the signature with `GITHUB_WEBHOOK_SECRET`; the worker
(`worker` service) then processes the stored event asynchronously.

Stop everything: `docker compose down` (add `-v` to also drop the database volume).

Troubleshooting:

- `503` on login/install/sync: a required GitHub App setting is missing in
  `.env` (app id, private key path, client id/secret, webhook secret, slug).
- Webhook deliveries return `401`: the App webhook secret does not match
  `GITHUB_WEBHOOK_SECRET`.
- Worker not processing: check `docker compose logs worker`; events fall
  back to inline processing when Redis is unreachable, so the API stays up.
- Backend container must pass its healthcheck before worker/web start
  (compose `depends_on`); inspect with `docker compose logs backend`.

### Backend local

```bash
cd backend
python -m pip install -e ".[dev]"
alembic upgrade head
ruff check .
mypy app
pytest
```

Copy `.env.example` to `.env` and fill GitHub App/OAuth values when they are
available. In development without credentials, `/health`, `/ready`, schema,
unit tests and fixture backfill still run; live App installation and sync return
`503` instead of falling back to a PAT.

## Status & Implemented

Live-verified on this repository (2026-12-10): GitHub App installed, OAuth
login, 90-day backfill (57 issues, 42 PRs, 379 PR files, 34 reviews,
54 comments, 28 commits at last sync), audit chain verifies. See
[`docs/field-study.md`](docs/field-study.md) for the descriptive snapshot
and its limits.

Implemented modules:

- Auth + GitHub App installation (verified installation ownership), tenant-scoped schema (multi-tenant by `tenant_id`)
- Metadata ingestion: backfill + webhook intake with signature verification and delivery dedupe; PR objects filtered out of the issues endpoint (#37)
- Async webhook processing via ARQ worker with inline fallback (#38)
- GraphQL PR file metadata (`pr_files`: path/additions/deletions only, never patch) (#61)
- AI-signal schema gated by unanimous consent (ADR-013) (#49)
- Stretch FR-21 Q&A over a fixed allowlist of team metrics and active findings, with citations and missing-data refusal (#77)
- Audit: canonical-JSON hashes, per-tenant checkpoint anchor files, verify endpoint (#58)
- Agreements + intervention ledger with before/after effect endpoint (#66)
- Pulse: pseudonymous submissions, n≥3-suppressed aggregates, Perception Gap (#67)
- Offline 60-team rule benchmark with reproducible manifest and provisional per-rule report (FR-18; ground truth pending human approval)
- Retention sweep (daily cron): raw/pulse/aggregate expiry, findings soft-delete, login anonymization; audit rows never purged (#70)
- Deploy: full compose stack (postgres, redis, backend, worker, web) + demo runbook (#59)

Key endpoints:

```text
GET  /health
GET  /ready
GET  /api/v1/auth/github/login
GET  /api/v1/auth/github/install
GET  /api/v1/auth/github/install/callback
GET  /api/v1/me
GET  /api/v1/tenants/{slug}/repos
POST /api/v1/tenants/{slug}/repos/{repo_id}/sync
GET  /api/v1/tenants/{slug}/audit
GET  /api/v1/tenants/{slug}/audit/verify
POST /api/v1/tenants/{slug}/agreements        (owner; audited)
GET  /api/v1/tenants/{slug}/agreements
POST /api/v1/tenants/{slug}/interventions    (owner/member; audited)
GET  /api/v1/tenants/{slug}/interventions/{id}/effect
POST /api/v1/tenants/{slug}/pulse/responses  (respondent key never returned)
GET  /api/v1/tenants/{slug}/pulse/aggregate
GET  /api/v1/tenants/{slug}/pulse/perception-gap
POST /api/v1/tenants/{slug}/ask               (allowlisted facts only; citations/refusal)
POST /api/v1/webhooks/github
```

## Documentation

- [`AGENTS.md`](AGENTS.md) — root AI agent guidelines (progressive disclosure map).
- [`docs/HANDOFF.md`](docs/HANDOFF.md) — evergreen project baseline, endpoints, active CI gates, and open waves.
- [`docs/01-requirements/product-brief.md`](docs/01-requirements/product-brief.md) — problem, positioning, MVP scope, ethics/consent boundaries.
- [`docs/01-requirements/mvp-acceptance.md`](docs/01-requirements/mvp-acceptance.md) — acceptance criteria with verifiable evidence (plus open TBDs).
- [`docs/01-requirements/use-cases.md`](docs/01-requirements/use-cases.md) — UC-01…09 with actor diagram (Mermaid).
- [`docs/02-architecture/architecture.md`](docs/02-architecture/architecture.md) — C4 context/container, module map (current vs target), dependency rules.
- [`docs/02-architecture/data-model.md`](docs/02-architecture/data-model.md) — ERD matching `backend/app/models.py`, field allowlist/denylist, retention, tenant isolation.
- [`docs/02-architecture/sequences.md`](docs/02-architecture/sequences.md) — install-verify, backfill-and-strip, webhook idempotency, audit verify.
- [`docs/adr/`](docs/adr/README.md) — architecture decision records and their current approval status.
- [`docs/traceability.md`](docs/traceability.md) — FR ↔ module ↔ test ↔ acceptance matrix.
- [`docs/field-study.md`](docs/field-study.md) — descriptive field study on this repository (snapshot 2026-12-10).
- [`benchmark/README.md`](benchmark/README.md) and [`docs/04-quality/benchmark-results.md`](docs/04-quality/benchmark-results.md) — synthetic benchmark inputs, reproduction steps and provisional rule metrics.
- [`docs/BUILD-CONTRACT.md`](docs/BUILD-CONTRACT.md) — invariants (I-01…I-14) and decision register; synced copy, do not edit directly.

## Privacy Boundary

The system processes GitHub collaboration metadata only. It never reads or stores source code, diffs, patches, blobs, comment bodies, or commit bodies. Findings are team- or module-level; individual scoring and ranking are out of scope.

## License

MIT — see [`LICENSE`](LICENSE). Copyright (c) 2026 SE2026-T07 — Entropy.
