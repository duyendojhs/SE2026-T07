# ADR-004 — YAML rule DSL instead of hard-coded rules

- **Status:** Accepted
- **Date:** 2026-10-21
- **Deciders:** SE2026-T07 — Entropy

## Context

Rules such as stale PR, review concentration, and WIP exceeded need adjustable thresholds and explainable output. Hard-coding them in Python makes them hard to test, hard to version, and opaque.

## Decision

- Rules are defined in versioned YAML.
- Every rule carries:
  - `id`, `version`, `title`, `severity`, `scope`;
  - `when` (all/any/not);
  - `evidence` (mandatory field paths);
  - `action`, `confidence`, `suppression`.
- The engine receives deterministic facts; it never touches the DB directly.
- `priority_score` is computed deterministically. The LLM never ranks findings.
- No rule may create a person-level finding.

## Consequences

- Rules are testable offline with fixtures.
- Threshold changes require a version bump and test updates.
- YAML schema validation and a rule registry are required.
- Every finding carries evidence, so it can be explained.
