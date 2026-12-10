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
- PR size: soft cap ~400 changed lines (same threshold as the Review-depth rule). AI-generated code does not exempt a PR from this cap: split large work into stacked PRs instead of one giant PR.
- Stacked PRs under squash merges: merge the base PR first, let GitHub retarget the child to `main`, and wait for CI on the new base before approving/merging the child. Rebase the child with `git rebase --onto main <old-base> <child-branch>` — a plain rebase replays commits that squash already landed and reports false conflicts. Never merge a child into an intermediate branch.
- Squash note for metrics: squash leaves one commit per PR on `main`, so commit-based metrics and `commit.ai_coauthored` must be computed from per-PR commits (`/pulls/{n}/commits`), not from squash commits. See #101.
- Labels and milestones are mandatory on issues/PRs. See `docs/traceability.md` for FR mapping.
