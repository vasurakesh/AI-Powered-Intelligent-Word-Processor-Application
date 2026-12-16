#!/usr/bin/env bash
# Back up the database and stored documents of a running WordAI installation.
#
#   ./scripts/backup.sh [backup-directory]
#
# Creates <dir>/wordai-<timestamp>/ with:
#   database.sql.gz    PostgreSQL dump (pg_dump, plain SQL)
#   documents.tar.gz   uploaded images, imported files and language models (/data/documents)
#   env.backup         a copy of .env (contains secrets: store the backup securely)
set -euo pipefail

cd "$(dirname "$0")/.."
DEST_ROOT="${1:-./backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
DEST="${DEST_ROOT}/wordai-${STAMP}"
mkdir -p "${DEST}"

# shellcheck disable=SC1091
set -a; [ -f .env ] && . ./.env; set +a
DB="${POSTGRES_DB:-wordprocessor}"
DB_USER="${POSTGRES_USER:-wordprocessor}"

echo "Dumping database ${DB}..."
docker compose exec -T db pg_dump -U "${DB_USER}" -d "${DB}" --no-owner --clean --if-exists | gzip > "${DEST}/database.sql.gz"

echo "Archiving document storage..."
docker compose exec -T backend tar -C /data/documents -czf - . > "${DEST}/documents.tar.gz"

[ -f .env ] && cp .env "${DEST}/env.backup" && chmod 600 "${DEST}/env.backup"

( cd "${DEST}" && sha256sum database.sql.gz documents.tar.gz > SHA256SUMS )
echo "Backup written to ${DEST}"
du -sh "${DEST}"
