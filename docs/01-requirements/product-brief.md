# Product Brief — GitHub Project Coach (SE2026-T07)

**Topic:** AI-03 — GitHub Project Coach for student teams
**Team:** SE2026-T07 — Entropy
**Status:** in-repo specification (v1.2, 2026-12-10). This file defines what the product must achieve; requirements detail lives in this file, `use-cases.md`, and `mvp-acceptance.md` in this repository.
**Related:** [`mvp-acceptance.md`](mvp-acceptance.md) · [`use-cases.md`](use-cases.md) · [`../BUILD-CONTRACT.md`](../BUILD-CONTRACT.md) · [`../../PRIVACY.md`](../../PRIVACY.md) · [`../adr/`](../adr/README.md)

> The original assignment wins on any conflict. Non-negotiable technical invariants live in `docs/BUILD-CONTRACT.md` §2 (I-01…I-14); this file does not replace them.

---

## 1. Original assignment (AI-03)

| Field | Value |
|---|---|
| Problem / goal | Read issue/PR/commit metadata from authorized repos and produce progress reports and collaboration-risk signals, without auto-concluding scores |
| Mandatory MVP | GitHub OAuth/App; dashboard; stale issue/PR detection; contribution map; weekly summary; explainable rules |
| Suggested stack | GitHub API; Node/Python; PostgreSQL; optional LLM summary |
| Mandatory GitHub evidence | API mocks; rule tests; rate-limit handling; audit log; privacy statement |
| Team size | 3–5 students |

## 2. Positioning (one sentence)

> **GitHub Project Coach helps student teams see progress, collaboration risk, and review coverage — including AI-assisted code — without turning the team into surveillance subjects.**

## 3. Problem

Student teams on GitHub often cannot see which PRs are stalled, which issues are forgotten, or whether reviews concentrate on one or two people. Progress reports rely on feeling, not data. When AI writes code, code merges but nobody understands it well enough for the defense. Teams also lack proof that the tracking tool never reads source code.

The product reads **metadata** from repos the team authorizes, computes metrics, detects bottlenecks, explains them with evidence, and recommends actions.

## 4. Actors

| Actor | Need | Rights |
|---|---|---|
| Team lead | Install the App, administer the workspace, see team health | Administration only: install, settings, data deletion. **Sees no extra personal data** |
| Member | Own work, shared warnings, team contribution map | Dashboard, findings, symmetric contribution map; delete/withdraw consent for own data |
| Auditor / lecturer | Verify the system stores no code content | Transparency page only, if granted a link |

Lecturers are **not product users**: no lecturer dashboard, no scores, no rankings.

## 5. The product is not

- Not a scoring or member-ranking tool.
- Not a lecturer surveillance dashboard.
- Not Kanban, task assignment, or team chat.
- Not an AI-code detector for discipline.
- No storage of diffs, patches, blobs, file content, or issue/PR/comment bodies. Text (commit messages, bodies) is **processed transiently in memory** to derive metadata, then discarded — the privacy statement must say this plainly.

## 6. Mandatory MVP

| # | Capability | Required outcome | Notes |
|---|---|---|---|
| 1 | GitHub OAuth/App | Login, install App on a repo, store installation **only after verifying `installation_id` belongs to the user** | No PAT; no long-lived token fallback |
| 2 | Metadata ingestion | 90 days of issue/PR/review/commit metadata + webhooks for new events | Filter PRs out of the issues endpoint to avoid double counting |
| 3 | Team-level metrics | Cycle time, review latency, WIP, stale, review concentration, throughput | Always show `n`; small samples labeled "weak signal" |
| 4 | Progress report | Issues closed/opened per week, PRs merged per week, milestone completion % | No milestones in repo → throughput only, stated explicitly |
| 5 | Stale issue/PR detection | Detect long-inactive issues/PRs with evidence links | Rules in the detailed plan §8.6 |
| 6 | Contribution map | Person x activity matrix; **symmetric, no score, no ranking** | Commit column may be hidden when data is unreliable |
| 7 | Explainable rules | YAML rules with ID, version, severity, evidence, confidence, action | Every finding states what would falsify it |
| 8 | Dashboard | 4 headline metrics + top-3 actions + finding links | p95 ≤ 1.5 s warm; ≤ 3 s cold |
| 9 | Weekly summary | 3–5 bullets, every number cited | Validator + template fallback on LLM failure |
| 10 | Audit + privacy statement | Verifiable hash-chain audit log; states what is read/not read, retention | Canonical JSON; checkpoint anchored outside the DB |
| 11 | Rate-limit handling | Respect limits, backoff, `Retry-After`; survive 403/429 | Offline tests with 403/429 fixtures |

## 7. Progress report (mandatory in the assignment)

| Metric | Definition | Display |
|---|---|---|
| `issues_closed_per_week` | Issues closed in the week | Absolute count + `n`; compare last 4 weeks |
| `issues_opened_per_week` | Issues opened in the week | Absolute count, next to closed |
| `prs_merged_per_week` | PRs merged in the week | Absolute count + `n` |
| `milestone_completion` | Closed / total issues in milestone | % + "x/y issues"; empty milestone hidden |
| `scope_change` | Issues added/removed from milestone in the week | Absolute count; warn on large changes |

Milestone forecasting (Monte Carlo, P50–P80 interval) is **Should**, not MVP.

## 8. Differentiators (Should — outside MVP)

| Feature | Idea | Conditions / limits |
|---|---|---|
| Review depth | Detect large PRs approved too fast with 0 comments (rubber-stamp review) | Rule runs independent of the AI flag; `pr.ai_signal` is annotation only, enabled only with full consent; defaults: PR ≥ 400 lines, approval < 5 min, 0 review comments |
| Readiness map | Module x member matrix of who wrote/reviewed what, for defense prep | Needs `pr_files`; without file paths, downgrade the feature — never fetch patches to compensate |
| Milestone forecast | Probability interval (P50–P80) for milestone completion | Monte Carlo on throughput; < 6 weeks of data = "weak signal" only |

All three are **Should**: MVP passes without them. AI is detected only via self-declared signals (bot agent, branch prefix, `Co-authored-by` trailer); this is not fraud detection.

## 9. Ethics, privacy, consent bounds

- No person-level finding/score/rank. Findings stay at team/module level.
- Never store source code, diff, patch, blob, body, `diff_hunk`.
- Consent records version + timestamp + scope. Withdrawal → personal data deleted/anonymized within 24h; contribution-map row hidden. AI flag requires consent from **every** member.
- Multi-tenant by `tenant_id`. One team's data never leaks to another.
- AI only narrates audited facts. It never computes numbers or ranks findings.

## 10. Acceptance

See [`mvp-acceptance.md`](mvp-acceptance.md) — each criterion carries verifiable evidence. The 3 Should criteria are tracked separately from the 12 MVP criteria.

## 11. Related documents

| Document | Role |
|---|---|
| `docs/BUILD-CONTRACT.md` | Invariants (I-01…I-14), decision register, minimum acceptance. Synced copy; do not edit directly |
| `PRIVACY.md` | Repo privacy policy |
| `docs/adr/` | Architecture decisions (ADR-001…009) |
| `docs/02-architecture/` | Architecture, diagrams, data model |
| `docs/traceability.md` | FR ↔ module ↔ test ↔ acceptance matrix |

> **Final principle:** metadata only, never code; no scores, no rankings; every conclusion carries evidence and states when data is weak.
