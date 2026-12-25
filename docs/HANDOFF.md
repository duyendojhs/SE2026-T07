# SE2026-T07 Handoff Summary

Evergreen state summary for new agent and contributor sessions. Contains no secrets, tokens, or private credentials. Update this file on milestone PRs.

## Baseline
- **Architecture:** Modular monolith (ADR-001). Backend (`backend/`): FastAPI, Pydantic v2, SQLModel, PostgreSQL 16, Redis 7, ARQ. Frontend (`frontend/`): Next.js 16.4.5 App Router, TypeScript, Tailwind CSS, Vitest.
- **Latest Alembic head:** `a8d7c6e5f401` (`issue_title_undo`).
- **Contract:** `docs/BUILD-CONTRACT.md` (`I-01`..`I-14`, `D-01`..`D-22`). Do not edit directly.
- **ADR status:** See `docs/adr/README.md`. `ADR-015` (frontend module boundaries) remains `Proposed` pending team acceptance vote.

## Delivery Surfaces
- **Online production:** Coolify runs `compose.coolify.yml`, pulling prebuilt GHCR images (`ghcr.io/duyendojhs/se2026-t07-backend`, `ghcr.io/duyendojhs/se2026-t07-web`, tagged `sha-<7>`) with runtime `API_ORIGIN`, `BACKFILL_DAYS=150` (full semester history), and `SYNC_COOLDOWN_SECONDS=300` (v2.1 immutable CD chain: `CI Gate` → `Release & Multi-Arch Images` → `Deploy Production`).
  - Web: `https://ghcoach.duyendo.id.vn`
  - API: `https://ghcoach-api.duyendo.id.vn`
  - Edge & ops: Cloudflare WAF rate-limiting active; `se2026-backup.timer` (`systemd`) runs automated Postgres backups on VPS with live Cloudflare R2 3-2-1 offsite copies; external `/ready` uptime monitor active.
- **Offline self-hosted (Win/macOS/Linux):** `compose.release.yml` pulls multi-arch GHCR images (`ghcr.io/duyendojhs/se2026-t07-backend`, `ghcr.io/duyendojhs/se2026-t07-web`) with dual-mode `DEMO_MODE`. Latest release: **`v1.1.0`**.
- **Local dev:** `compose.yml` builds locally with Postgres, Redis, backend, worker, and web.

## Active Required Branch Checks
Required checks on `main`: **`CI Gate`** (`.github/workflows/ci.yml`) and **`Security Gate`** (`.github/workflows/security.yml`).
- **`CI Gate`** aggregates:
  1. `lint-and-types` — governance presence, `ruff check .`, `ruff format --check .`, `mypy app`, `npm run lint` (`ADR-015`), `npm run typecheck`, `npm run format:check`.
  2. `backend-tests` — Postgres 16 + Redis 7 services, `alembic upgrade head` / `downgrade -1` / `upgrade head` / `alembic check`, privacy/allowlist/AST/OpenAPI gates, Redis+PG integration (`0 skipped` enforced), `pytest --cov=app --cov-fail-under=85`.
  3. `frontend-tests` — `npm ci`, `npm test`, `npm run build`.
  4. `frontend-ui` — `npm ci`, Playwright Chromium, `npm run build`, `npm run test:ui` against the production standalone build with synthetic API data: full-page smoke and main user-path checks across routes (#294), layout and axe checks at 390x844 and 1366x768, keyboard scrolling of the weekly progress table, and no 5xx from any page.
  5. `docker-fullstack-smoke` — `scripts/ci/verify_compose_env.py`, full `docker compose up -d --build`, `scripts/ci/docker_smoke.py`.
- **`Security Gate`** aggregates: Gitleaks secret scan, CodeQL (`python`, `javascript-typescript`), Trivy FS/IaC/container image scans, Bandit/`pip-audit`/`npm audit`, and PR-only Dependency Review (skipped cleanly on `push`/`schedule`).

## Known Deferred Items & Next Steps
- Offsite backup destination live: Cloudflare R2 3-2-1 offsite Postgres backup configured via `se2026-backup.timer`.
- Nightly quality gates (`.github/workflows/nightly.yml`): enforced `mutmut` kill-rate floor (`84.2%` measured on `app/ai/validator.py`, floor `70%`) and 65-team synthetic regression & boundary suite F1 floor (`min_F1=0.941`, floor `0.90`; real-world accuracy tracked separately via `scripts/eval/export_blind_snapshots.py`, `scripts/eval/cohens_kappa.py`, and `docs/04-quality/human-eval-results.md`).
- Merged Wave P4b/privacy/field-study updates: offline dual-mode `DEMO_MODE` sandbox with fail-closed production guard (#292), opt-in active `ingestion` consent grant (ADR-013 Option A, #271/#289), and 150-day live aggregate field-study snapshot in `docs/field-study.md` (prospective 21-day intervention window started `2026-12-25`).
- Dependabot (`.github/dependabot.yml`): weekly grouped `minor-and-patch` PRs with `7d` cooldown (`14d` major / `7d` minor / `3d` patch), `rebase-strategy: disabled`, `pip` security-CVE-alerts-only (`open-pull-requests-limit: 0`), and locked major pins per `ADR-014`/`ADR-015`.
- Active teammate scopes (do not overlap): check open GitHub issues and PRs before modifying DES simulator (`#72`).

## Rules for Updating This File
- Keep it under ~80 lines; point to source files and GitHub issues instead of duplicating long specs.
- Never paste `.env` values, tokens, webhook URLs, or private keys here.
