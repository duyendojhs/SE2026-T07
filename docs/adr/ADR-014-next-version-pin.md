# ADR-014 — Frontend version pin: Next.js 16.4.5

- **Status:** Accepted
- **Date:** 2026-12-12
- **Deciders:** SE2026-T07 — Entropy
- **Supersedes:** the frontend-version line of ADR-001 and the version pin in BUILD-CONTRACT D-01
- **Related:** ADR-001; BUILD-CONTRACT D-01; issue #8

## Context

ADR-001 and BUILD-CONTRACT D-01 pinned Next.js 14 when the frontend was scaffolded at 14.2.35. Dependabot then moved the pin from 14.2.35 to 16.4.3 and later to 16.4.5. The governing documents were not updated with those merges, so the repository stated two versions at once: 14 in `.ai/AGENTS.md`, `docs/02-architecture/architecture.md`, D-01, ADR-001, and issue #8; 16 in `frontend/package.json` and `README.md`.

## Decision

- The single frontend version is **Next.js 16.4.5**, pinned exactly in `frontend/package.json`. `eslint-config-next` carries the matching 16.4.5 pin.
- ADR-001 remains Accepted for the modular-monolith decision. Only its frontend-version line is superseded by this ADR. The ADR-001 body is not rewritten.
- BUILD-CONTRACT D-01 is updated to Next.js 16.4.5 in contract v1.3. Every other governing document states 16.4.5.
- A future major or minor bump of `next` requires a new ADR before merge. A Dependabot patch bump inside the pinned minor requires updating every document that states the version in the same PR.

## Consequences

- One version is stated everywhere: package manifest, lockfile, agent directives, architecture doc, contract, and README.
- Issue #8 stays as the historical scaffold record. Its version statement is superseded by this ADR; the correction is recorded on #8 itself.
- Downgrading to 14 is rejected: the running skeleton, lockfile, and CI already build on 16.4.5, and no code depends on 14-only behavior being restored.
