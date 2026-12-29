#!/usr/bin/env bash
set -euo pipefail

# Nightly PostgreSQL backup + WAL retention script (RPO <= 15 min)
BACKUP_DIR="${BACKUP_DIR:-/backups}"
DB_NAME="${POSTGRES_DB:-duty_forge}"
DB_USER="${POSTGRES_USER:-duty_forge}"
DB_HOST="${POSTGRES_HOST:-db}"
DB_PORT="${POSTGRES_PORT:-5432}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
STAMP="$(date -u +%Y%m%dT%H%M%SZ)"

mkdir -p "${BACKUP_DIR}/full" "${BACKUP_DIR}/wal"

OUT_FILE="${BACKUP_DIR}/full/${DB_NAME}_${STAMP}.dump"
echo "[backup] Starting pg_dump -> ${OUT_FILE}"
pg_dump \
  --host="${DB_HOST}" \
  --port="${DB_PORT}" \
  --username="${DB_USER}" \
  --dbname="${DB_NAME}" \
  --format=custom \
  --compress=6 \
  --file="${OUT_FILE}"

sha256sum "${OUT_FILE}" > "${OUT_FILE}.sha256"

echo "[backup] Pruning full dumps and WAL files older than ${RETENTION_DAYS} days"
find "${BACKUP_DIR}/full" -type f -name "*.dump*" -mtime +"${RETENTION_DAYS}" -delete
find "${BACKUP_DIR}/wal" -type f -mtime +"${RETENTION_DAYS}" -delete

echo "[backup] Complete: ${OUT_FILE}"
