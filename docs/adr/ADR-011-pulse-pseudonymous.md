# ADR-011 — Pulse survey: pseudonymous to server, anonymous to team

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** SE2026-T07 — Entropy
- **Related:** invariants I-06/I-07 in `docs/BUILD-CONTRACT.md`; ADR-013 (consent model); issues #67 (pulse backend), #68 (pulse UI), #188 (separate pulse consent)

## Context

The weekly pulse measures team perception (Perception Gap, D-12). Small teams (3–5 members) make anonymity fragile: with tiny groups, raw per-person answers are effectively identifiable. The pulse must collect honest signal without becoming a per-person record.

## Decision

- **Separate consent (amended 2026-12-21, issue #188):** submitting a pulse response requires an active `pulse` consent scope (brief item d, alias `d`, ADR-013). `POST /api/v1/tenants/{slug}/pulse/responses` returns `403` without it. `GET /api/v1/tenants/{slug}/pulse/aggregate` remains readable by tenant roles (aggregate only, `n >= 3`). On rollout, pulse responses collected before scope `pulse` existed were purged by a data migration, since nobody had granted separate pulse consent.
- **Storage:** pulse responses store only `respondent_key = HMAC(member_id + week_start + salt)` (invariant I-06), the week, question id, and the answer value. The salt is a server-side secret. `respondent_key` is never returned by any API.
- **Dedupe:** one response per member per question per week, enforced by the respondent key — the server can prevent duplicates without storing identity.
- **Aggregation floor:** results are exposed only as aggregates over **n ≥ 3 distinct respondents** for that week/question (invariant I-07). Below the floor, the API returns a suppression state, never counts of 1–2.
- **Response contract (amended 2026-12-21, issue #187):** `GET /api/v1/tenants/{slug}/pulse/aggregate?week_start=YYYY-MM-DD` returns `week_start`, `respondents`, `suppressed`, and `questions.{satisfaction,learning,support}.{mean,suppressed}`.
  - `respondents` is `0` only when nobody answered, an integer `≥ 3` at or above the floor, and **`null` when `1 ≤ n ≤ 2`** so the exact count is never disclosed.
  - `suppressed` is `true` whenever `n < 3`.
  - Every question `mean` is `null` with `suppressed: true` below the floor; values are never coerced to `0`.
- **No linkage:** pulse data is never joined to activity data or member identity in any API response or UI view. Perception Gap metrics consume aggregates only.
- **Withdrawal:** when a member withdraws `pulse` consent, their pulse rows are deleted inline immediately by recomputing respondent keys for the retention window; aggregates recompute without them and may drop below the floor (then suppressed); re-granting does not backfill past answers. Withdrawing `ingestion` still deletes pulse rows as part of the personal-data purge.
- **Retention:** pulse responses kept 90 days, aggregates only in outputs (see retention issue #70).

## Consequences

- The server can enforce one-vote-per-week and honour withdrawal, but nobody — including the lead — can reconstruct who answered what from stored data.
- Small weeks will often be suppressed. That is accepted: a suppressed week is honest; a de-anonymized one is a privacy failure.
- Implementation (#67) must include tests: key never in API output, n<3 suppression, duplicate submission rejected, withdrawal removes rows.
