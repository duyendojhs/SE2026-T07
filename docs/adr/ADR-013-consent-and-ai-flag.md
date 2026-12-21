# ADR-013 — Consent model and the AI-flag gate

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** SE2026-T07 — Entropy
- **Related:** ADR-009 (no individual score), ADR-003 (metadata-only); issues #49 (schema), #50 (review-depth rule); `PRIVACY.md`

## Context

Three features touch personal activity data: metadata ingestion, the symmetric contribution map, and the AI signal (`pr.ai_signal`) used to annotate Review-depth findings. The AI flag is sensitive in an academic setting: it can expose who authored a PR that a rule then questions. Consent must therefore be explicit, granular, and revocable — and the flag must default to off.

## Decision

Consent is recorded per member, per scope, with four independent items:

- **(a) Ingestion** — storing the member's GitHub activity metadata (issues, PRs, reviews, commits).
- **(b) Map display** — showing the member's counts in the symmetric contribution map.
- **(c) AI signal** — deriving `commit.ai_coauthored` / `pr.ai_signal` for the member's work and showing the annotation on team-level findings.
- **(d) Pulse survey** — submitting the optional weekly pseudonymous pulse survey (amended 2026-12-21, issue #188; separate consent required by the product brief).

Rules:

1. **No default opt-in.** No item is granted implicitly. Each record stores member, scope item, consent version, granted timestamp, and withdrawal timestamp. No free-text consent payloads.
2. **The AI flag requires unanimous consent (c).** If any current workspace member has not granted (c) — or has withdrawn it — the workspace flag is off: `pr.ai_signal` stays unset/false for every PR, and findings carry no AI annotation.
3. **The fast-review rule is independent of the flag.** Rule `review_too_fast` runs with or without AI signals. The flag only adds annotation; disabling the finding itself is a separate rule toggle.
4. **Withdrawal is immediate and total for its scope.** Withdrawing (b) hides the member's map row. Withdrawing (d) deletes that member's pulse rows inline immediately by recomputing respondent keys; aggregates recompute and may drop below the reporting floor (then suppressed), and re-granting does not backfill answers. Withdrawing (a) triggers deletion/anonymization of that member's personal data within 24h (including pulse rows), recorded in audit. Withdrawing (c) disables the workspace AI flag until full consent (c) exists again. Every grant and withdrawal is recorded in audit.
5. **Team function never blocks on consent.** Dashboard team metrics and findings keep working when one member withdraws; only that member's personal data and the AI flag are affected.
6. **Bots are out of scope.** Bot accounts hold no consent and never appear in person metrics; bot-opened PRs may still receive the annotation when the workspace flag is on.

## Consequences

- Schema work (#49) must store consent records and evaluate rule 2 at ingestion/read time; a static one-time check is not enough.
- The privacy statement must name the AI flag, who can see it, the unanimity rule, and the non-disciplinary purpose (follow-up PR from this ADR).
- Review-depth findings stay team-level and never name a person in the title (ADR-009), because evidence links can still reveal authorship.
- Cost: one more table and gate checks. Accepted — without this gate the AI flag must not ship at all.
