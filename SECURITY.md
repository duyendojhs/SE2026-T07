# Security Policy

## Supported Versions

Security fixes are maintained on the default branch (`main`) and the latest release line:

| Version | Supported |
| --- | --- |
| `v1.1.x` / `main` | Yes |
| `< v1.1.0` | No |

## Reporting a Vulnerability

Please **do not** report security vulnerabilities in public GitHub issues or pull requests.

Instead, report suspected vulnerabilities privately through GitHub's **Security** tab (**Report a vulnerability** / Private Vulnerability Reporting) on [`duyendojhs/SE2026-T07`](https://github.com/duyendojhs/SE2026-T07/security/advisories/new).

Please include:

- A clear description of the issue and affected endpoint, component, or workflow.
- Minimal reproduction steps or a proof of concept (without real user secrets or tokens).
- Potential impact (for example: tenant isolation bypass, privacy invariant violation, authentication bypass, or audit chain tampering).

We aim to acknowledge reports within **72 hours** and share a remediation timeline or mitigation plan once reproduced.

## Security & Privacy Design Guarantees

This project enforces metadata-only, tenant-isolated operation as documented in [`PRIVACY.md`](PRIVACY.md) and [`docs/BUILD-CONTRACT.md`](docs/BUILD-CONTRACT.md):

- **Zero source code retention:** `patch`, `diff`, `blob`, `diff_hunk`, and comment/issue bodies are stripped before persistence or logging (`strip_payload()`).
- **Strict multi-tenant isolation:** Every business query scopes by the session-verified `tenant_id` (`require_tenant()`).
- **GitHub App authentication only:** No Personal Access Token (PAT) fallback is supported; session cookies are signed `HttpOnly` JWTs and OAuth callbacks use an independent CSRF nonce cookie.
- **Tamper-evident audit log:** Append-only per-tenant SHA-256 hash chain with external checkpoint anchors (`AUDIT_CHECKPOINT_PATH`).
- **Automated security gates:** CI runs Gitleaks, CodeQL (Python and JavaScript/TypeScript), Trivy (filesystem, IaC, and container images), Bandit, `pip-audit`, `npm audit`, and dependency review on pull requests.
