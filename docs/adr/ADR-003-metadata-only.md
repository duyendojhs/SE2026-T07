# ADR-003 — Metadata-only and field allowlist

- **Status:** Accepted
- **Date:** 2026-10-21
- **Deciders:** SE2026-T07 — Entropy

## Context

The product analyses collaboration process. It does not need source code. Storing code, diffs, patches, or comment/commit bodies creates privacy risk and exceeds the project scope.

## Decision

- Read metadata only through the GitHub API.
- Apply a field allowlist before any DB write or log line.
- Never read or store:
  - `patch`, `diff`, `blob`, file content;
  - comment bodies;
  - commit bodies/footers.
- `commit.message` is read transiently only to extract the first line as `message_subject` (max 200 characters).
- Comments store only `body_length` and `has_code_block`.
- `strip_payload()` runs before DB writes and before logging.

## Consequences

- Lower privacy risk and storage volume.
- Some code-level analysis is deliberately excluded.
- Fixture tests must prove forbidden keys never persist; log-redaction tests are required.
- If GitHub returns no separate file paths, drop module-level features instead of fetching patches.
