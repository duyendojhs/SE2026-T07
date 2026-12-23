# Privacy and security boundaries

- Session authentication and owner/member role authorization are required.
- Tenant slug must match the authenticated session. Repository lookup is scoped by both tenant UUID and repository UUID.
- Simulator model input is an immutable allowlist of tenant/repository scope, PR number, created/draft/review/merge/close metadata. The API never returns those identities.
- The extractor selects only PR/review lifecycle columns. It does not query source files, patches, diffs, file paths, commit messages, comments, review bodies, credentials, or member performance data.
- Bot status is transiently derived from a reviewer login suffix `[bot]`; reviewer names are not passed to the model or response.
- Historical lifecycle facts are truncated strictly before the fit cutoff. The current model only stores current draft status, so historical draft transitions are unresolved and historical mode remains unavailable.
- Requests/results are not persisted. The simulator service makes no external network calls. No migration or dependency is introduced.
- Responses contain aggregate metrics and counts only. There are no per-person scores or PR traces.

The design is still subject to human review of review eligibility, bot policy, draft/review-ready chronology, historical calibration windows, viewer permissions, and resource limits before any production rollout.
