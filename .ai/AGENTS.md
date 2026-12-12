# SE2026-T07 Engineering Guidelines for AI Agents

## 1. Technology Stack & Environment Constraints
- **Backend**: Python 3.12, FastAPI, Pydantic v2, SQLModel, PostgreSQL 16.
- **Frontend**: Next.js 16.4.5 (App Router; version pinned in `frontend/package.json`), TypeScript, Tailwind CSS, Lucide Icons.
- **Code Hygiene**: Ruff (Formatting & Linting for Python), ESLint & Prettier (Frontend).
- **Runtime Environment**: Docker Compose (`compose.yml`).

## 2. Non-Negotiable Directives
1. **Zero-Code Retention Policy**:
   - Strictly prohibit fetching, persisting, or analyzing raw source code from student repositories.
   - Process metadata only: commit SHAs, timestamps, commit subjects, issue/PR states, and review events. Never store comment bodies, commit bodies, diffs, patches, or file contents.
   - Findings must be team- or module-level; never create an individual-level "silent member" or performance score.
2. **Rate-Limit Resilience**:
   - All GitHub API integration modules must inspect `X-RateLimit-Remaining` and `X-RateLimit-Reset` headers.
   - Implement exponential backoff, retry mechanisms, and local caching.
3. **Deterministic & Offline Verification**:
   - All automated test suites must execute offline using pre-configured mock fixtures in `backend/tests/mocks/`.
   - Never initiate external HTTP calls during CI/test runs.
4. **Explainable Findings**:
   - The Rule Engine must return structured findings containing explicit reasoning (`rule_id`, `trigger_reason`, `metrics`).
   - Do not generate arbitrary scores or biased personal assessments.
5. **Production Quality**:
   - Refrain from placeholder implementations (e.g., `// TODO: implement later`).
   - Require comprehensive type annotations and corresponding unit tests for every new module.

## 3. GitHub Language & Style (Mandatory)

- **English only on GitHub.** Commit messages, PR titles/bodies, issues, reviews, and comments must be in English. Vietnamese is for local chat only, never on GitHub.
- **Be direct. No hedging.** State Approve / Request changes / Block clearly. Ban filler such as "maybe", "perhaps", "it seems", "could consider". Say what is wrong and what must change.
- **Short and complete.** One point per line. Lead with the decision or required action. Every review comment contains: location, problem, required change — or the explicit label `non-blocking`.
- **No vague praise, no vague criticism.** "Looks good" and "please fix" are both banned. Name the file, line, evidence, or test that decides the point.
- **Titles and commits:** Conventional Commits, imperative mood, English (`docs(spec): add MVP acceptance (#20)`).
- **Agents follow this too.** An agent posting on GitHub writes exactly as a human reviewer would under these rules. No neutral summaries, no apologies, no chat-style filler.
- **Work log on the issue.** While working, post progress comments on the issue: start (plan/branch), each material checkpoint, verification evidence. Link the PR on the issue. Never close silently — the closing comment names what shipped, where, and how it was verified. The issue timeline is the audit trail.