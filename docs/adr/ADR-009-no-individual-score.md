# ADR-009 — No individual score/ranking

- **Status:** Accepted
- **Date:** 2026-12-10
- **Deciders:** SE2026-T07 — Entropy
- **Related:** invariant I-04 in `docs/BUILD-CONTRACT.md`; FR-08, FR-16; [`docs/01-requirements/product-brief.md`](../01-requirements/product-brief.md) §5, §9

## Context

The assignment requires progress reports and collaboration-risk signals, and forbids automatic scoring. The system still holds enough metadata to compute per-person indices (PRs, reviews, commits), so the pressure to "score" members is real. The product must refuse that by design, not only in the UI.

## Decision

- **No person-level score, rank, or finding.** Findings exist only at team or module level, with `rule_id`, evidence, and severity. Never `subject_login`, `individual_score`, `rank`, or a person's name in a finding title.
- **No `silent_member` or equivalent.** Absence from the data is never interpreted as underperformance.
- **Contribution map = raw counts, symmetric:** person x activity (PRs opened, reviews, issues closed, commits). Every member sees the same data at the same depth. No total, no ranking, no sorting by total activity. The team lead gains administration rights only — no private per-person view.
- **Bots are excluded** from person metrics and the contribution map. Bot-opened PRs stay in scope for the team-level Review-depth rule (the AI flag is annotation only; see ADR-013 when written).
- Any rule that produces a finding about an identified person is rejected in PR review, however correct its logic looks.

## Consequences

- Every finding must be expressible as a team/module problem with an action (split the PR, pair reviews, add a checklist) instead of an accusation against a person.
- The frontend has no ranking screen to switch on later. Adding one requires a superseding ADR.
- Consent withdrawal removes the member's row from the map. Absence is never rendered as a zero score.
- Accepted trade-off: no ready-made "contribution leaderboard" for lecturers/auditors. That is the assignment's intent; the Transparency/audit surface is where the discipline is proven.
