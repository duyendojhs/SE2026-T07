# SE2026-T07 Agent Guidelines

## 1. Stack & Architecture
- **Product:** GitHub Project Coach — web application, modular monolith (ADR-001).
- **Backend (`backend/`):** Python 3.12, FastAPI, Pydantic v2, SQLModel, PostgreSQL 16, Redis 7, ARQ.
- **Frontend (`frontend/`):** Next.js 16.4.5 (App Router, pinned in `frontend/package.json`), TypeScript, Tailwind CSS, Vitest.
- **Delivery:** Coolify online (`compose.coolify.yml`), offline self-hosted (`compose.release.yml`), local dev (`compose.yml`).

## 2. Reading Order
1. `docs/BUILD-CONTRACT.md` — frozen invariants (`I-01`..`I-14`) and decision register (`D-01`..`D-22`).
2. `docs/HANDOFF.md` — current baseline, live endpoints, CI map, open work pointers.
3. `docs/02-architecture/architecture.md` — module map and BE/FE dependency rules.
4. `docs/adr/README.md` — ADR status (do not treat `Proposed` ADRs as `Accepted`).
5. `CONTRIBUTING.md` — workflow, PR size cap, work log rules.
6. `frontend/AGENTS.md` — Next.js 16 notice (read `node_modules/next/dist/docs/` before Next.js edits).

## 3. Non-Negotiable Invariants
- **Metadata only (`I-01`..`I-03`):** Never fetch, persist, or log source code, diffs, patches, blobs, comment bodies, or commit bodies. Run `strip_payload()` before any DB write or log line.
- **No individual scoring (`I-04`):** Findings are team- or module-level only. Never rank or score individuals.
- **Tenant isolation (`I-05`):** Every business query filters by `tenant_id` resolved from session/URL — never client input.
- **Pulse privacy (`I-06`..`I-07`):** Pseudonymous responses; never return respondent keys; suppress aggregates when `n < 3`.
- **AI grounding (`I-08`):** LLM narrates allowlisted facts only with citations/refusal; never computes metrics or reads raw GitHub data.
- **GitHub App only (`I-09`):** No PAT fallback. Respect `X-RateLimit-Remaining` and `X-RateLimit-Reset` with backoff and caching.
- **Append-only audit (`I-10`):** Canonical-JSON hash chain; never edit or delete audit rows.
- **Deterministic offline tests:** No external HTTP calls in CI or unit/component tests; use mocks/fixtures (`backend/tests/mocks/`, `httpx.MockTransport`).

## 4. Verification Commands
Run from repo root (fail-fast, mirrors CI):
```bash
./scripts/verify.sh               # Linux/macOS (flags: --backend, --frontend, --compose, --all)
```
```powershell
.\scripts\verify.ps1              # Windows (flags: --backend, --frontend, --compose, --all)
```
Per-package commands:
- **Backend (`cd backend`):** `ruff check .`, `ruff format --check .`, `mypy app`, `alembic upgrade head`, `pytest`
- **Frontend (`cd frontend`):** `npm run lint`, `npm run typecheck`, `npm run format:check`, `npm test`, `npm run build`
- **Compose (repo root):** `python scripts/ci/verify_compose_env.py`

## 5. GitHub & Review Rules
- **English only on GitHub:** commits, branches, PRs, issues, reviews, and code comments. Vietnamese is for local chat only.
- **Be direct. No hedging.** Lead with Approve / Request changes / Block. Cite file, line, and evidence; mark optional notes `non-blocking`.
- **Conventional Commits:** imperative mood, reference issue (`docs(harness): add root AGENTS.md (#209)`).
- **Branches:** `feat/<scope>`, `fix/<scope>`, `docs/<scope>`, `test/<scope>`, `ci/<scope>`. Never push directly to `main`.
- **PR size cap:** ~400 net hand-authored changed lines. Split larger work into stacked PRs.
- **Work log on the issue:** comment start (plan/branch), checkpoints, and verification evidence. Link the PR; never close silently.
- **Review independence:** AI agents must never self-approve their own PRs or approve under the author's account. Final merge requires green `CI Gate`, `Security Gate`, and an independent review approval.

## 6. Protected & Teammate Zones
- Do not edit `docs/BUILD-CONTRACT.md` or `PRIVACY.md` without explicit authorization.
- Never commit `.env`, API tokens, webhook secrets, or `.pem` keys.
- Check open issues/PRs before touching active teammate areas (`theanh-28`, `AnHoang15`).
- Required branch checks on `main` are `CI Gate` (`.github/workflows/ci.yml`) and `Security Gate` (`.github/workflows/security.yml`).
