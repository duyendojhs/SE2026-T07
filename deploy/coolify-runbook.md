# Coolify Production Runbook (`SE2026-T07`)

Secret-free IaC contract for the Coolify VPS deployment. **Never commit `.env` values, tokens, webhook URLs, PEM contents, or private VPS IPs here.**

## 1. Resource Configuration & Immutable GHCR Architecture
- **Compose file:** `compose.coolify.yml` (internal ports `3000`/`8000`; Traefik handles TLS).
- **Domains:** Web `https://ghcoach.duyendo.id.vn`, API `https://ghcoach-api.duyendo.id.vn`.
- **Prebuilt GHCR pull (zero VPS builds):** `backend`, `worker`, and `web` pull public, Trivy-scanned multi-arch images (`ghcr.io/duyendojhs/se2026-t07-backend:${IMAGE_TAG:-latest}` and `ghcr.io/duyendojhs/se2026-t07-web:${IMAGE_TAG:-latest}`). Strict linear CD chain: `Continuous Integration` → `Release & Multi-Arch Images` (build, scan, attest, push `sha-<7>`) → `Deploy Production` (updates `IMAGE_TAG=sha-<7>` on Coolify and triggers pull).
- **Commit SHA parity:** `Release & Multi-Arch Images` bakes `APP_GIT_SHA` into the backend image at CI build time so `/health` reports the exact deployed commit SHA without rebuilding on the VPS.
- **Alembic head:** `c1d2e3f4a5b6` (`repository_sync_ownership_fencing`, PR #398; applied automatically by the backend entrypoint on startup).
- **Log rotation:** All 5 services in `compose.coolify.yml` use `json-file` (`max-size: "10m"`, `max-file: "3"`). In `compose.release.yml`, those same 5 runtime services configure `json-file` rotation, while the one-shot `audit-volume-init` helper omits logging options (`compose.yml` omits `json-file` rotation for local development).

## 2. GitHub App Private Key Mount (Non-Root `appuser`)
`backend/Dockerfile` runs as non-root system user/group `appuser`. Mount the host key read-only so rebuilds never drop it:
- **Host path:** `/opt/se2026-secrets/github-app.pem`
- **Container path:** `/run/secrets/github-app.pem:ro`
- **Compose env var:** `GITHUB_PRIVATE_KEY_PATH=/opt/se2026-secrets/github-app.pem`

Apply permissions on the VPS:
```bash
sudo chown root:999 /opt/se2026-secrets /opt/se2026-secrets/github-app.pem
sudo chmod 750 /opt/se2026-secrets
sudo chmod 640 /opt/se2026-secrets/github-app.pem
```
Verify the container group ID matches `999` after base-image upgrades:
```bash
docker compose -f compose.coolify.yml exec backend id -g
```

## 3. Environment Variables (Names Only)
Mark these **Runtime-only** in Coolify so secret rotations do not invalidate Docker build cache:
- Core & fail-closed prod (`APP_ENV=production`): `APP_ENV`, `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `SESSION_SECRET`, `AUDIT_HMAC_SECRET`, `COOKIE_SECURE` (`true`), `WITHDRAWAL_MARKER_HMAC_SECRET`, `WITHDRAWAL_MARKER_KEY_ID`, `WITHDRAWAL_MARKER_PREVIOUS_SECRETS`
- GitHub App: `GITHUB_APP_ID`, `GITHUB_APP_SLUG`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GITHUB_WEBHOOK_SECRET`, `GITHUB_OAUTH_REDIRECT_URI`, `GITHUB_PRIVATE_KEY_PATH`
- Origins, tenant & sync: `FRONTEND_URL`, `CORS_ORIGINS`, `TENANT_SLUG`, `TENANT_NAME`, `BACKFILL_DAYS` (`150` in production for a full ~21-week semester), `SYNC_COOLDOWN_SECONDS` (`300` default cooldown between manual repo syncs), `AUDIT_CHECKPOINT_PATH` (external hash-chain checkpoint anchor)
- Optional LLM: `LLM_ENABLED`, `LLM_PROVIDER`, `LLM_API_KEY`, `LLM_MODEL`, `LLM_BASE_URL`, `LLM_TIMEOUT_SECONDS`, `LLM_MAX_TOKENS`, `LLM_REASONING_MAX_TOKENS`, `LLM_DAILY_BUDGET`

Fail-closed startup (`app/consents/preflight.py`) aborts boot when `APP_ENV=production` if `SESSION_SECRET` or `AUDIT_HMAC_SECRET` is the dev default or shorter than 32 chars, or if `COOKIE_SECURE` is `false`.

**Runtime web origin & image tag (Runtime-only):**
- `IMAGE_TAG`: Managed automatically by `.github/workflows/deploy.yml` (`sha-<7>`). Defaults to `latest`.
- `API_ORIGIN=https://ghcoach-api.duyendo.id.vn`: Injected into the `web` container at runtime and rendered by `frontend/src/app/layout.tsx` into `<meta name="gpc-api-origin" content="..." />`. One immutable `se2026-t07-web` image serves both online Coolify (`API_ORIGIN=https://ghcoach-api.duyendo.id.vn`) and offline `compose.release.yml` (fallback `http://localhost:8000`).

## 4. Recommended Cloudflare WAF / Rate-Limit Rules
- `/api/v1/auth/*` — strict per-IP rate limit (e.g., 20 req/min, block/challenge on burst).
- `/api/v1/tenants/*/ask` — tighter per-IP rate limit (e.g., 10 req/min) to protect daily LLM budget.

## 5. Cutover Status (Completed at `v1.2.0`)
Live production runs the immutable GHCR pull chain (`CI Gate` → `Release & Multi-Arch Images` → `Deploy Production`), currently released at `v1.2.0`. Reference steps retained for disaster recovery or repo recreation:
1. Repository secrets configured (`COOLIFY_DEPLOY_WEBHOOK_URL`, `COOLIFY_API_TOKEN`) without echoing values:
   - `gh secret set COOLIFY_DEPLOY_WEBHOOK_URL --repo duyendojhs/SE2026-T07`
   - `gh secret set COOLIFY_API_TOKEN --repo duyendojhs/SE2026-T07`
2. Trigger a manual deploy check and confirm `docker_smoke.py` passes (`live_sha == deployed_sha`, `401` on `/api/v1/me`, security headers):
   - `gh workflow run deploy.yml --repo duyendojhs/SE2026-T07`
3. Keep the legacy raw GitHub `push` auto-deploy webhook (`id: 728243163`) disabled so deploys stay strictly gated:
   - `gh api -X PATCH repos/duyendojhs/SE2026-T07/hooks/728243163 -F active=false`
4. Tag offline releases and verify GitHub Release + multi-arch GHCR images (latest: `v1.2.0`):
   - `git tag v1.2.0 && git push origin v1.2.0`

## 6. Automated Backups & Restore Drill
`scripts/ops/backup_postgres.sh` runs daily via the VPS `systemd` timer `se2026-backup.timer` (invoking `se2026-backup.service` with root-only `/opt/se2026-secrets/backup.env` and live Cloudflare R2 3-2-1 offsite copies via `rclone` with `no_check_bucket = true`; local backups keep 14 days):
```bash
systemctl status se2026-backup.timer
sudo systemctl start se2026-backup.service   # manual backup run
```
Restore drill (test into a scratch DB before touching prod):
```bash
gunzip -c /var/backups/se2026-t07/db_<timestamp>.sql.gz | \
  docker exec -i <postgres-container> psql -U "$POSTGRES_USER" "$POSTGRES_DB"
```

## 7. Rollback Procedure
1. **Instant rollback (~30s, no rebuild):** Set `IMAGE_TAG=sha-<good-7>` in Coolify Environment Variables and click **Redeploy** (pulls the previously scanned immutable GHCR image directly).
2. **Git rollback:** `git revert <bad-sha> && git push origin main` (flows through `Continuous Integration` → `Release & Multi-Arch Images` → `Deploy Production`).
3. **Verify:** `python3 scripts/ci/docker_smoke.py --api-url https://ghcoach-api.duyendo.id.vn --web-url https://ghcoach.duyendo.id.vn --expect-sha <good-sha> --check-security-headers`

## 8. Audit Checkpoint Anchor Backfill (Upgrades & Lost Volume)
When enabling `AUDIT_CHECKPOINT_PATH` on an existing deployment (or recovering after a lost `audit_anchors` volume), existing checkpoints have no anchor file on disk and `/transparency` reports `Chain invalid` (`checkpoint anchor missing`) until repaired or the next 1,000-entry checkpoint is reached.

Run the one-time operator repair inside the running `backend` container:
```bash
# Preview affected workspaces without writing files:
docker compose -f compose.coolify.yml exec backend python -m app.audit.backfill_anchors --dry-run

# Verify DB chains, write missing anchor files, and record audit.anchor_backfilled:
docker compose -f compose.coolify.yml exec backend python -m app.audit.backfill_anchors
```
- The command verifies each workspace's hash chain and latest checkpoint before writing a missing anchor, **never overwrites** an existing anchor file, and **aborts** without writing if a chain fails verification.
- A backfilled anchor protects future verification from the time it is written; it does not prove that the database was unmodified before the anchor existed.
