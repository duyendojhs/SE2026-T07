# SE2026-T07 Handoff Summary

Evergreen state summary for new agent and contributor sessions. Contains no secrets, tokens, or private credentials. Update this file on milestone PRs.

## Baseline
- **Architecture:** Modular monolith (ADR-001). Backend (`backend/`): FastAPI, Pydantic v2, SQLModel, PostgreSQL 16, Redis 7, ARQ. Frontend (`frontend/`): Next.js 16.4.5 App Router, TypeScript, Tailwind CSS, Vitest.
- **Latest Alembic head:** `a8d7c6e5f401` (`issue_title_undo`).
- **Contract:** `docs/BUILD-CONTRACT.md` (`I-01`..`I-14`, `D-01`..`D-22`). Do not edit directly.
- **ADR status:** See `docs/adr/README.md`. `ADR-015` (frontend module boundaries) remains `Proposed` pending team acceptance vote.

## Delivery Surfaces
- **Online production:** Coolify runs `compose.coolify.yml`.
  - Web: `https://ghcoach.duyendo.id.vn`
  - API: `https://ghcoach-api.duyendo.id.vn`
- **Offline self-hosted (Win/macOS/Linux):** `compose.release.yml` pulls multi-arch GHCR images (`ghcr.io/duyendojhs/se2026-t07-backend`, `ghcr.io/duyendojhs/se2026-t07-web`). Note: release image publishing (`.github/workflows/release.yml`) is planned for Wave 4.
- **Local dev:** `compose.yml` builds locally with Postgres, Redis, backend, worker, and web.

## Active CI Gates (`.github/workflows/ci.yml`)
Single required check on `main`: **`CI Gate`**, aggregating:
1. `lint-and-types` — governance presence, `ruff check .`, `mypy app`, `npm run lint` (`ADR-015`), `npm run typecheck`, `npm run format:check`.
2. `backend-tests` — Postgres 16 + Redis 7 services, `alembic upgrade head` / `downgrade -1` / `upgrade head` / `alembic check`, privacy/allowlist tests, Redis+PG integration (`0 skipped` enforced), `pytest --cov=app --cov-fail-under=85`.
3. `frontend-tests` — `npm ci`, `npm test`, `npm run build`.
4. `docker-fullstack-smoke` — `scripts/ci/verify_compose_env.py`, full `docker compose up -d --build`, `scripts/ci/docker_smoke.py`.

## Known Deferred Items & Next Waves
- `ruff format --check .` deferred in CI pending a dedicated formatting PR (see `ci.yml` shortcut comment).
- Wave 3 (planned): production container hardening (non-root, fail-closed preflight, headers), backend AST boundary tests, OpenAPI snapshot gate, `security.yml`, `nightly.yml`, `dependabot.yml`.
- Wave 4 (planned): `release.yml` (multi-arch GHCR + GitHub Releases), CI-gated `deploy.yml` with live SHA smoke verification, Postgres backup script, Coolify runbook.
- Active teammate scopes (do not overlap): check open GitHub issues and PRs before modifying frontend a11y/Chromium CI (`#204`) or DES simulator (`#72`).

## Rules for Updating This File
- Keep it under ~80 lines; point to source files and GitHub issues instead of duplicating long specs.
- Never paste `.env` values, tokens, webhook URLs, or private keys here.
