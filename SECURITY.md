# Security Policy

## Supported Versions

Security fixes are maintained on the default branch (`main`) and the latest release line:

| Version | Supported |
| --- | --- |
| `v1.2.x` (`main`) | Yes |
| `< v1.2.0` | No |

## Reporting a Vulnerability

> [!CAUTION]
> **Never report security vulnerabilities or suspected PII/source-code leaks in public GitHub issues or pull requests.** Always use private disclosure so we can remediate before public exposure.

Report suspected vulnerabilities privately through GitHub's **Security** tab (**Report a vulnerability** / Private Vulnerability Reporting) on [`duyendojhs/SE2026-T07`](https://github.com/duyendojhs/SE2026-T07/security/advisories/new).

Please include:

- A clear description of the issue and affected endpoint, component, or workflow.
- Minimal reproduction steps or a proof of concept (without real user secrets or tokens).
- Potential impact (for example: tenant isolation bypass, privacy invariant violation, authentication bypass, or audit chain tampering).

We aim to acknowledge reports within **72 hours** and share a remediation timeline or mitigation plan once reproduced.

## Security & Privacy Guarantees

This project enforces metadata-only, tenant-isolated operation as documented in [`PRIVACY.md`](PRIVACY.md) and [`docs/BUILD-CONTRACT.md`](docs/BUILD-CONTRACT.md):

| Area | Guarantee | Enforcement |
| --- | --- | --- |
| **Zero-Code Retention** | No source code, diffs, patches, blobs, or comment/issue bodies are persisted or logged | `strip_payload()` drops `patch`, `diff`, `blob`, `diff_hunk`, and bodies before persistence or logging |
| **Webhook Integrity** | All inbound GitHub webhooks are cryptographically verified | HMAC-SHA256 signature verification (`X-Hub-Signature-256`) |
| **Tenant Isolation** | Every business query is strictly scoped to a single tenant | Session-verified `tenant_id` enforced via `require_tenant()` |
| **Authentication** | GitHub App authentication only (no Personal Access Token fallback) | Signed `HttpOnly` JWT session cookies + independent OAuth CSRF nonce cookie |
| **Tamper-Evident Audit Log** | Append-only per-tenant audit trail | Per-tenant SHA-256 hash chain with external checkpoint anchor (`AUDIT_CHECKPOINT_PATH`) |
| **CI Security Gates** | Automated scanning on every pull request | Gitleaks, CodeQL (Python & JS/TS), Trivy (FS, IaC, images), Bandit, `pip-audit`, `npm audit`, and dependency review |
