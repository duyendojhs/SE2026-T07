# Contributing — SE2026-T07

## Quick Local Setup

| Component | Prerequisite | Setup & Run |
| --- | --- | --- |
| **Backend** | Python 3.12+ | `cd backend && pip install -e ".[dev]"` then `uvicorn app.main:app --reload` |
| **Frontend** | Node.js 20+ | `cd frontend && npm ci` then `npm run dev` |
| **Full Stack (Docker)** | Docker Desktop / Compose | Copy [`.env.example`](.env.example) to `.env`, then run `docker compose -f compose.yml up --build` |

## Local Verification

Run the unified verification script (mirrors `.github/workflows/ci.yml`, fail-fast) before opening or updating a PR:

- **Windows (PowerShell):** `.\scripts\verify.ps1` (see [`scripts/verify.ps1`](scripts/verify.ps1))
- **macOS / Linux (Bash):** `./scripts/verify.sh` (see [`scripts/verify.sh`](scripts/verify.sh))

Supported flags: `--backend`, `--frontend`, `--compose`, `--all` (default when no flags are passed).

## Branch, Commit & PR Conventions

- **Branches:** `feat/<scope>`, `fix/<scope>`, `docs/<scope>`, `test/<scope>`, `ci/<scope>`.
- **Commits:** Conventional Commits, imperative mood, English. Reference the issue: `docs(spec): add use cases (#21)`.
- **Single-responsibility PRs:** Link the issue (`Closes #21`), state what is in scope and out of scope, and keep PRs under the **~400 changed-line soft cap** (same threshold as the Review-depth rule). AI-generated code is not exempt — split large work into stacked PRs.
- **Labels & milestones:** Mandatory on all issues and PRs. See [`docs/traceability.md`](docs/traceability.md) for FR mapping.
- **Worktree hygiene:** Keep your branch/worktree clean of untracked scratch files, build artifacts, and unrelated edits before pushing.
- **Stacked PRs under squash merges:** Merge the base PR first, let GitHub retarget the child to `main`, and wait for CI on the new base before approving/merging the child. Rebase the child with `git rebase --onto main <old-base> <child-branch>` (a plain rebase replays squashed commits and creates false conflicts). Never merge a child into an intermediate branch.
- **Squash note for metrics:** Squash leaves one commit per PR on `main`, so commit-based metrics and `commit.ai_coauthored` must be computed from per-PR commits (`/pulls/{n}/commits`), not from squash commits (see `#101`).

## Mandatory Invariants & Language Policy

### Language Policy

- **GitHub surface = English only:** commits, branches, PR titles/bodies, issues, reviews, and comments.
- Vietnamese is allowed only in local chat. Never post Vietnamese on GitHub.
- Full rule (binding for contributors and AI agents): [`.ai/AGENTS.md`](.ai/AGENTS.md) section 3.

### Engineering Invariants

- **Zero-Code Retention:** Never persist or log source code, diffs, patches, blobs, or comment/issue bodies (`strip_payload()`). See [`PRIVACY.md`](PRIVACY.md) and [`docs/BUILD-CONTRACT.md`](docs/BUILD-CONTRACT.md).
- **`PRIVACY.md` parity:** Any change to [`PRIVACY.md`](PRIVACY.md) must be mirrored identically in [`frontend/content/PRIVACY.md`](frontend/content/PRIVACY.md).
- **OpenAPI snapshot:** Backend schema changes must keep the committed OpenAPI snapshot in sync.
- **Single Alembic head:** Database migrations must maintain a single linear Alembic head (no branched migration heads).

### Review & Approval Hygiene

- **Style:** Direct, short, complete — one point per line. Lead with the decision: `Approve` / `Request changes` / `Block`. No hedging words ("maybe", "perhaps", "it seems"). State the problem and the required change.
- **Evidence:** Review comments must cite `file + line + evidence`. Mark optional suggestions `non-blocking`.
- **Merge gate:** Requires **1 approval from a non-author** and green CI. `main` is protected; no direct pushes.

### Issue Work Log (Mandatory)

- Comment progress on the **issue** while working: start (plan + branch), each material checkpoint (what landed, what failed), and verification evidence (tests/CI output summary).
- Link the PR on the issue as soon as it opens. Never close an issue silently: the closing comment must state what shipped, where (PR/commit), and how it was verified.
- The issue timeline is the audit trail. If it is not written there, it did not happen.

## Pre-PR Checklist

- [ ] All commits, PR title/body, and issue comments are in English.
- [ ] Local verification passes (`.\scripts\verify.ps1` or `./scripts/verify.sh`).
- [ ] Zero-Code Retention preserved; `PRIVACY.md` and `frontend/content/PRIVACY.md` match if touched.
- [ ] OpenAPI snapshot updated (if backend routes/schemas changed) and Alembic has a single head (if migrations changed).
- [ ] PR is linked to an issue (`Closes #<n>`), carries required labels and milestone, and stays within ~400 changed lines.
- [ ] Issue timeline updated with checkpoint and verification evidence.
