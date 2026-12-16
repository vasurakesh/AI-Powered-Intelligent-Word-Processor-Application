#!/usr/bin/env bash
# Restore a backup made by backup.sh into the running installation.
#
#   ./scripts/restore.sh backups/wordai-20261216-101500
#
# WARNING: replaces the current database and document storage.
set -euo pipefail

cd "$(dirname "$0")/.."
SRC="${1:?Usage: restore.sh <backup-directory>}"
[ -f "${SRC}/database.sql.gz" ] || { echo "No database.sql.gz in ${SRC}" >&2; exit 1; }

if [ -f "${SRC}/SHA256SUMS" ]; then
  ( cd "${SRC}" && sha256sum -c SHA256SUMS )
fi

# shellcheck disable=SC1091
set -a; [ -f .env ] && . ./.env; set +a
DB="${POSTGRES_DB:-wordprocessor}"
DB_USER="${POSTGRES_USER:-wordprocessor}"

read -r -p "This replaces all current documents and users. Type RESTORE to continue: " answer
[ "${answer}" = "RESTORE" ] || { echo "Cancelled."; exit 1; }

echo "Stopping application containers..."
docker compose stop nginx backend celery-worker celery-beat

echo "Restoring database..."
gunzip -c "${SRC}/database.sql.gz" | docker compose exec -T db psql -v ON_ERROR_STOP=1 -q -U "${DB_USER}" -d "${DB}"

if [ -f "${SRC}/documents.tar.gz" ]; then
  echo "Restoring document storage..."
  docker compose run --rm --no-deps -T --entrypoint sh backend -c \
    'find /data/documents -mindepth 1 -delete && tar -C /data/documents -xzf -' < "${SRC}/documents.tar.gz"
fi

echo "Starting application..."
docker compose up -d
echo "Restore complete."
