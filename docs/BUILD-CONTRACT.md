# SE2026-T07 — BUILD CONTRACT

**Topic:** AI-03 — GitHub Project Coach for student teams
**Team:** SE2026-T07 — Entropy
**Version:** 1.3 — 2026-12-12
**Status:** frozen contract for Build work in this repository. The governing documents are the files in this repository: this contract, `docs/01-requirements/`, `docs/02-architecture/`, `docs/adr/`, and `PRIVACY.md`.
**Note:** English is the language of this repository surface. On any conflict between this contract and an ADR, the newer ADR supersedes the section it names.

---

## 0. How to use

Build reads in this order:

1. This file — invariants, locked decisions, gates, acceptance checks.
2. `docs/01-requirements/` and `docs/02-architecture/` — product and system detail.
3. `docs/adr/` — architecture decisions. A newer ADR supersedes the older decision it names.

Rules:

- One sprint at a time.
- Do not edit this contract, `PRIVACY.md`, or `.ai/AGENTS.md` unless the task says so.
- Before coding: print the work checklist.
- After coding: run the relevant acceptance checks.
- Contract vs ADR conflict: **stop, report, never pick a side yourself**. The resolution is a superseding ADR.

---

## 1. Product boundary

- One workspace per **team**; multi-tenant schema by `tenant_id`.
- No lecturer or whole-class dashboard.
- No cross-team comparison.
- No scoring, ranking, or person-level findings.
- Metadata only; **never read source code**.
- No Kanban/task management, no mobile/CLI clients, no automatic writes to the repo.
- Target level 4–5: explainable rule engine, collaboration graph, closed loop, simulator, field study, benchmark, privacy/audit.

---

## 2. Invariants — never violate

| ID | Invariant |
|---|---|
| **I-01** | Metadata-only: never read/store `patch`, `diff`, `blob`, file content, source code. |
| **I-02** | Never store comment bodies; only `body_length`, `has_code_block`, and a GitHub link if needed. |
| **I-03** | Never store commit body/footer. `commit.message` is transient only; store the first line as `message_subject` (max 200 chars). |
| **I-04** | No person-level finding/score/ranking. Findings are team- or module-level. No `silent_member`. |
| **I-05** | Multi-tenant: every business table has `tenant_id`; every query filters by tenant. |
| **I-06** | Pulse: pseudonymous to the server, anonymous to the team; store only `respondent_key = HMAC(member_id + week_start + salt)`; the API never returns `respondent_key`; submission requires active separate `pulse` consent (scope d). |
| **I-07** | Pulse aggregates only at `n ≥ 3`; never join pulse data to individual records; below the floor respondent counts 1–2 are withheld (`null`). |
| **I-08** | AI narrates from facts only; never computes numbers; citations, validator, refusal on missing data. |
| **I-09** | No PAT fallback. GitHub App only, minimum permissions. |
| **I-10** | Audit is an append-only hash chain; never delete mid-chain entries; retention uses checkpoint + archive. |
| **I-11** | Never log payloads, tokens, `Authorization`, comment bodies, `patch`, or error response bodies. |
| **I-12** | No hard-coded tenant; `updated_at` is never a stale signal. |
| **I-13** | Bot accounts never count as members. |
| **I-14** | Unmerged PRs have no cycle time of 0; they are censored. |

---

## 3. Decision register

| ID | Decision | Minimum acceptance |
|---|---|---|
| **D-01** | Modular monolith: FastAPI + PostgreSQL 16 + Redis/ARQ + Next.js 16.4.5. No microservices. | `docker compose up` works; CI green. |
| **D-02** | One workspace = one team; every table has `tenant_id`. | No query without a tenant filter. |
| **D-03** | Field allowlist; `strip_payload()` before DB/log. | Payloads with `patch`/`diff`/`body` never reach the DB. |
| **D-04** | `EXTRACT_ONLY_FIELDS = {"commit.message"}`; store `message_subject` only. | Test: commit body never enters the DB. |
| **D-05** | Comment endpoint takes metadata only; never `body`. | DB has no `comment_body`/`body` columns. |
| **D-06** | YAML rule DSL; every rule carries `id`, `version`, `severity`, `scope`, `when`, `evidence`, `action`, `confidence`. | Offline rule tests; findings carry evidence. |
| **D-07** | Deterministic `priority_score`; the LLM never ranks findings. | Same facts → same score. |
| **D-08** | AI narrates only; allowlisted facts in prompts; citations in output; validator rejects unsourced numbers. | 20-case LLM eval; refusal case passes. |
| **D-09** | Q&A on facts is Stretch S5, not MVP; separate endpoint/tool allowlist. | If built: prompt-injection tests + separate eval. |
| **D-10** | Repo Replay is Could S5; metadata timeline; never reads code. | If built: no diff/patch. |
| **D-11** | Weekly 3-question pulse; pseudonymous to server, anonymous to team; `n ≥ 3`; separate pulse consent (d) required to submit; withdrawal deletes the member's rows immediately. | API never returns `respondent_key`; UI never shows identity; UI gates the survey on active pulse consent. |
| **D-12** | Perception Gap: `flow_score = 1 - min(cycle_time_p50 / target_cycle, 1)`; `collab_score = 1 - review_load_hhi`; `composite = 0.5*flow + 0.5*collab`. | `target_cycle` from the agreement; otherwise 6-week median baseline, stated explicitly. |
| **D-13** | Closed loop: 6-week baseline + 3-week pre-intervention; interventions start S3. Pre/post 3 weeks when data suffices. | Median + bootstrap CI report; no % below n=5. |
| **D-14** | Field-study fallback: T07 with < 4 weeks of data or < 3 merged PRs → no quantitative pre/post; interviews + pulse + benchmark only. | Report states "insufficient data to judge effectiveness". |
| **D-15** | ITS only with ≥ 8 weekly points and ≥ 3 post-intervention points; otherwise pre/post + qualitative. | Never run ITS on insufficient points. |
| **D-16** | Simulator is a discrete-event simulation, not ML prediction; backtest at weeks 7–9 only pre-intervention. With S3 intervention: holdout fit 1–4, predict 5–6, or synthetic. | Report MAPE + CI + caveats. |
| **D-17** | Benchmark: 60 synthetic teams = 7 archetypes x 8 + 4 mixed edge (1 noisy, 1 missing-data, 1 bot-heavy, 1 revert-heavy). | Fixed seeds; manifest; ground truth; offline runs. |
| **D-18** | Per-tenant audit hash chain + checkpoint + archive; `actor_hash`, never login/email. | Chain verification; audit tests contain no login/email. |
| **D-19** | Retention: audit has no `deleted_at`; archive + checkpoint only. Findings use `status`/`deleted_at`. | Never delete mid-chain entries. |
| **D-20** | GitHub App; minimum permissions; rate-limit handling; ETag/cursor; no PAT fallback. | Rate-limit tests; idempotent backfill. |
| **D-21** | ADR sequencing: S0 needs 001–005; 006/008 before S1; 009 before S2; 007/011 before S4; 010/012 before S5. | ADR checklist matches sprints. |
| **D-22** | The T07 repo is scaffolding today; the field study must accept small N and the fallback. | Never overclaim results. |

---

## 4. Data-model guardrails

### Required tables

- `tenants`
- `members` (no login stored in findings/audit)
- `repos`
- `pull_requests`
- `issues`
- `reviews`
- `comments` (`body_length`, `has_code_block`)
- `commits` (`message_subject`)
- `metrics_daily`
- `findings`
- `agreements`
- `interventions`
- `pulse_responses`
- `audit_logs`
- `audit_checkpoints`

### Forbidden

- `patch`, `diff`, `blob`, `file_content`, `raw_content`
- `comment_body`
- `commit_body`
- `commit.message` in storage columns
- `respondent_key` in API responses
- Person-level finding/score tables
- Queries without `tenant_id`

### Audit

- `audit_logs` carries `prev_hash`, `entry_hash`, `actor_hash`, `timestamp`, `tenant_id`.
- No `deleted_at`.
- Retention jobs only archive + write checkpoints; never delete mid-chain entries.
- Verify from the latest checkpoint; missing checkpoint → `valid=unknown`, never `valid=true`.

---

## 5. Rule engine + AI guardrails

### Rule engine

- Versioned YAML DSL.
- Facts are deterministic; rules never access the DB directly.
- Every finding carries:
  - `rule_id`, `version`
  - `severity`
  - `scope`: `team` or `module`
  - `evidence`: field path + value
  - `action`
  - `confidence`
  - deterministic `priority_score`
- No rule creates a finding naming a person.
- `module_coverage_risk` runs only when the repo returns file paths; otherwise skip.
- `deadline_crunch` runs only with milestones; otherwise skip.

### AI

- The LLM writes narrative from given facts only.
- The LLM never computes metrics, priority, or finding selection.
- Prompt-injection guard:
  - facts are schema-validated JSON;
  - never pass raw comment/commit bodies;
  - output must cite fields.
- Validator:
  - numbers in output must match facts;
  - missing data → refusal template;
  - violation → non-LLM template fallback.
- Minimum LLM eval: 20 cases covering grounded summary, refusal, prompt injection, invented numbers.

---

## 6. Sprint gates

| Sprint | Weeks | Goal | Mandatory gate | Valid fallback |
|---|---|---|---|---|
| **S0** | 1 | Docs, ADRs, skeleton, compose, CI, fixtures | `docker compose up`; CI green; ADR-001..005 | None |
| **S1** | 2–3 | Auth + GitHub App + backfill + DB + audit | App installed on T07; 90-day ingest; `/health`; rate-limit test; ADR-006/008 done | App blocked → mock data + video backup; **never PAT** |
| **S2** | 4–5 | Metrics + 5 rules + findings API + tests | Offline rule tests; dashboard reads findings; ADR-009 done | Fewer than 5 rules if data is short; stated |
| **S3** | 6–7 | Dashboard + graph + grounded weekly summary + deploy T07 | 3 demo screens; 20-case LLM eval; real use from week 7 | Graph without file paths → review/co-change graph only |
| **S4** | 8 | Agreements + intervention + pulse + simulator | Preliminary before/after (2 post weeks) **or fallback §18.5**; backtest (or synthetic); pulse weeks 7–9; ADR-007/011 done | < 4 weeks or < 3 PRs → no quantitative pre/post |
| **S5** | 9–10 | Benchmark + field study + Replay/Q&A if time + polish | 60 synthetic teams; interviews; **3 full post weeks or fallback §18.5**; report; ADR-010/012 done | Cut Replay/Q&A if S3–S4 not green |

### Definition of Done (all sprints)

- CI green.
- No open P0/P1.
- Privacy/tenant/audit tests pass.
- No new large dependency without an ADR.
- No guide/PRIVACY/AGENTS edits outside the task.
- README/docs updated for the sprint.

---

## 7. Field-study fallback — detail

### When it triggers

Either condition:

- T07 has < 4 weeks of data, or
- T07 has < 3 merged PRs.

### What fallback means

- No quantitative pre/post.
- No effectiveness percentages.
- Only: semi-structured interviews, aggregate pulse, synthetic benchmark, qualitative observation.
- The report states:

> "Insufficient data to judge effectiveness; results are descriptive only."

### When data suffices

- 3-week pre/post; median + bootstrap CI.
- `n < 5` → no percentages.
- ITS only at `≥ 8 weekly points` and `≥ 3 post-intervention points`.
- No causal claims.
- State N=1, reflexivity, Hawthorne effect, deadline/exam confounders.

---

## 8. Benchmark

- 60 teams: 7 archetypes x 8 = 56, plus 4 mixed edge teams (1 noisy, 1 missing-data, 1 bot-heavy, 1 revert-heavy).
- Fixed seeds; record `benchmark/manifest.json`.
- Ground truth comes from the generator, never from an LLM.
- Run offline; no GitHub calls.
- Metrics: per-rule precision/recall/F1, false-positive rate, calibration where confidence exists.
- Never use the benchmark to grade students.

---

## 9. Acceptance checks

### Before merge

```text
[ ] No silent_member / individual_score / leaderboard in code.
[ ] No patch, diff, blob, comment_body, commit_body columns.
[ ] Every business table has tenant_id.
[ ] API never returns respondent_key.
[ ] Audit chain verifies; tests contain no login/email.
[ ] Log-redaction test: patch, token, Authorization, comment body.
[ ] Rate-limit test: 403/429 backoff, no loops.
[ ] Offline rule test: facts → finding + evidence.
[ ] 20-case LLM eval: grounded/refusal/injection.
[ ] Benchmark runs offline; manifest + seed recorded.
```

### Before demo

```text
[ ] 3 screens: overview, finding/evidence, graph or weekly summary.
[ ] Every finding has evidence + action + citation.
[ ] No personal metrics on the dashboard.
[ ] Pulse aggregates only at n ≥ 3.
[ ] Audit verification displays correctly.
```

---

## 10. Build protocol

### Before coding

1. Read the guide + this contract.
2. Identify the sprint.
3. Print the checklist: files to create/edit, tests to write, acceptance checks to run.
4. Missing decision → stop and ask.

### While coding

- Touch nothing outside the sprint scope.
- No schema changes outside migrations.
- No new packages without a reason.
- Small commits; clear messages.

### After coding

1. Run tests.
2. Run acceptance checks.
3. Print a short diff summary.
4. State: done, not done, risks, next steps.

---

## 11. Sample Build prompt

```text
You are Build. Before starting:

1. Read:
   - BUILD-CONTRACT.md
   - docs/01-requirements/ and docs/02-architecture/
   - docs/adr/

2. Work only on the assigned sprint.

3. Do not edit this contract/PRIVACY/AGENTS unless the task says so.

4. Before coding:
   - print the checklist of files to edit/create,
   - print the tests you will write,
   - print the acceptance checks you will run.

5. After coding:
   - run tests,
   - run acceptance checks,
   - print a short diff summary.

6. Contract vs ADR conflict:
   - stop,
   - report the conflict clearly,
   - never interpret it yourself.
```

---

## 12. Freeze status — closed

This contract is frozen in this repository, together with `PRIVACY.md`:

- S4/S5 gates carry the fallback conditions stated in §7.
- The backtest rules in §7 carry holdout/synthetic conditions.
- Level-4/level-5 evidence and data thresholds are stated in §7 and ADR-010.
- `PRIVACY.md` uses `items` instead of `answers`.

This contract is frozen. Any post-freeze change needs a new ADR and a contract update. Version 1.3 (2026-12-12) records ADR-014: the frontend pin is Next.js 16.4.5 superseding the Next.js 14 pin in D-01 and ADR-001.

---

## 13. Final principles

- Add no feature outside the plan.
- Never turn the dashboard into a personal-surveillance tool.
- Never overclaim from small-N data.
- Never hide model errors.
- Never claim "AI" without an eval.
- Never edit the guide to legitimize code; if the code is wrong, fix the code.
