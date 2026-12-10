# Contributing — SE2026-T07

## Language rule (mandatory)

- **GitHub surface = English only:** commits, branches, PR titles/bodies, issues, reviews, comments.
- Vietnamese is allowed only in local chat. Never post Vietnamese on GitHub.
- Full rule (also binding for AI agents): `.ai/AGENTS.md` section 3.

## Style rule

- Direct. Short. Complete. One point per line.
- Lead with the decision: Approve / Request changes / Block.
- No hedging words ("maybe", "perhaps", "it seems"). State the problem and the required change.
- Review comments name file + line + evidence. Mark optional points `non-blocking`.

## Work log (mandatory)

- Comment progress on the **issue** while working: start (plan + branch), each material checkpoint (what landed, what failed), and verification evidence (tests/CI output summary).
- Link the PR on the issue as soon as it opens. Never close an issue silently: the closing comment states what shipped, where (PR/commit), and how it was verified.
- The issue timeline is the audit trail. If it is not written there, it did not happen.

## Workflow

- Branch: `feat/<scope>`, `fix/<scope>`, `docs/<scope>`, `test/<scope>`, `ci/<scope>`.
- Commits: Conventional Commits, imperative, English. Reference the issue: `docs(spec): add use cases (#21)`.
- PR: link the issue (`Closes #21`), state scope and what is out of scope.
- Merge: 1 approval from a non-author + CI green. `main` is protected; no direct pushes.
- Labels and milestones are mandatory on issues/PRs. See `docs/traceability.md` for FR mapping.
