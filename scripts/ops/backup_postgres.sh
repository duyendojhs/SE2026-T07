#!/usr/bin/env bash
set -euo pipefail
umask 077

# Automated PostgreSQL backup with integrity verification, optional Cloudflare R2
# upload, and local retention pruning. Zero hardcoded secrets.

POSTGRES_USER="${POSTGRES_USER:-coach_user}"
POSTGRES_DB="${POSTGRES_DB:-github_coach_db}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/se2026-t07}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
POSTGRES_CONTAINER="${POSTGRES_CONTAINER:-}"
R2_REMOTE="${R2_REMOTE:-}"
R2_BUCKET_URI="${R2_BUCKET_URI:-}"
R2_ENDPOINT="${R2_ENDPOINT:-}"

if [ -z "$POSTGRES_CONTAINER" ]; then
  POSTGRES_CONTAINER="$(docker ps --filter "label=com.docker.compose.service=postgres" --format "{{.Names}}" | head -n 1)"
fi

if [ -z "$POSTGRES_CONTAINER" ]; then
  echo "ERROR: Running postgres container not found. Set POSTGRES_CONTAINER explicitly." >&2
  exit 1
fi

mkdir -p "$BACKUP_DIR"
TIMESTAMP="$(date -u +%Y%m%dT%H%M%SZ)"
BACKUP_FILE="${BACKUP_DIR}/db_${TIMESTAMP}.sql.gz"
TMP_FILE="${BACKUP_FILE}.part"

trap 'rm -f "$TMP_FILE"' EXIT

docker exec "$POSTGRES_CONTAINER" pg_dump -U "$POSTGRES_USER" --clean --if-exists "$POSTGRES_DB" | gzip -9 > "$TMP_FILE"

test -s "$TMP_FILE" || { echo "ERROR: Backup file is empty." >&2; exit 1; }
gzip -t "$TMP_FILE"

mv "$TMP_FILE" "$BACKUP_FILE"
echo "Backup verified: ${BACKUP_FILE}"

if [ -n "$R2_REMOTE" ]; then
  command -v rclone >/dev/null 2>&1 || { echo "ERROR: R2_REMOTE is set but rclone is not installed." >&2; exit 1; }
  rclone copy "$BACKUP_FILE" "$R2_REMOTE"
  echo "Uploaded to R2 via rclone: ${R2_REMOTE}"
elif [ -n "$R2_BUCKET_URI" ] || [ -n "$R2_ENDPOINT" ]; then
  if [ -z "$R2_BUCKET_URI" ] || [ -z "$R2_ENDPOINT" ]; then
    echo "ERROR: Set both R2_BUCKET_URI and R2_ENDPOINT for aws s3 cp uploads." >&2
    exit 1
  fi
  command -v aws >/dev/null 2>&1 || { echo "ERROR: R2_BUCKET_URI is set but aws CLI is not installed." >&2; exit 1; }
  aws s3 cp --endpoint-url "$R2_ENDPOINT" "$BACKUP_FILE" "${R2_BUCKET_URI%/}/$(basename "$BACKUP_FILE")"
  echo "Uploaded to R2 via aws s3: ${R2_BUCKET_URI%/}/$(basename "$BACKUP_FILE")"
fi

find "$BACKUP_DIR" -maxdepth 1 -name "db_*.sql.gz" -type f -mtime "+${RETENTION_DAYS}" -delete
echo "Retention cleanup done (kept last ${RETENTION_DAYS} days in ${BACKUP_DIR})."
