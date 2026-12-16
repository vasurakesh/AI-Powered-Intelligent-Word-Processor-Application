#!/bin/sh
# Container entrypoint. Usage: entrypoint.sh web | worker | beat | <any command>
set -e

wait_for_db() {
  if [ "${DB_ENGINE:-postgres}" = "sqlite" ]; then return 0; fi
  echo "Waiting for PostgreSQL at ${POSTGRES_HOST:-localhost}:${POSTGRES_PORT:-5432}..."
  i=0
  until python -c "import os, psycopg; psycopg.connect(host=os.environ.get('POSTGRES_HOST','localhost'), port=os.environ.get('POSTGRES_PORT','5432'), dbname=os.environ.get('POSTGRES_DB','wordprocessor'), user=os.environ.get('POSTGRES_USER','wordprocessor'), password=os.environ.get('POSTGRES_PASSWORD',''), connect_timeout=3).close()" 2>/dev/null; do
    i=$((i + 1))
    if [ "$i" -ge 60 ]; then echo "Database not reachable after 120s" >&2; exit 1; fi
    sleep 2
  done
}

case "$1" in
  web)
    wait_for_db
    python manage.py migrate --noinput
    python manage.py collectstatic --noinput -v 0
    # (Re)builds the offline base language model from the bundled corpus (about a second).
    python manage.py build_language_model
    python manage.py ensure_admin
    if [ "${LOAD_DEMO_DATA:-false}" = "true" ]; then python manage.py seed_demo; fi
    exec uvicorn config.asgi:application --host 0.0.0.0 --port 8000 \
      --workers "${WEB_CONCURRENCY:-3}" --proxy-headers --forwarded-allow-ips="*" \
      --timeout-keep-alive 30 --log-level "${UVICORN_LOG_LEVEL:-info}"
    ;;
  worker)
    wait_for_db
    exec celery -A config worker --loglevel "${CELERY_LOG_LEVEL:-info}" --concurrency "${CELERY_CONCURRENCY:-2}"
    ;;
  beat)
    wait_for_db
    exec celery -A config beat --loglevel "${CELERY_LOG_LEVEL:-info}" --schedule /tmp/celerybeat-schedule
    ;;
  *)
    exec "$@"
    ;;
esac
