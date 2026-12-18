#!/usr/bin/env bash
# Load models packed by ollama-export-model.sh into the offline server's Ollama container and
# switch the word processor to use the first one.
#
#   ./scripts/ollama-import-model.sh dist/ollama-models-llama3.2_3b.tar.gz [--model llama3.2:3b] [--no-configure]
set -euo pipefail

cd "$(dirname "$0")/.."
ARCHIVE="${1:?Usage: $0 <ollama-models.tar.gz> [--model NAME] [--no-configure]}"
shift
MODEL=""
CONFIGURE=1
while [ "$#" -gt 0 ]; do
  case "$1" in
    --model) MODEL="${2:?--model needs a name}"; shift 2 ;;
    --no-configure) CONFIGURE=0; shift ;;
    *) echo "Unknown option $1" >&2; exit 1 ;;
  esac
done
[ -f "${ARCHIVE}" ] || { echo "File not found: ${ARCHIVE}" >&2; exit 1; }
if [ -f "${ARCHIVE}.sha256" ]; then (cd "$(dirname "${ARCHIVE}")" && sha256sum -c "$(basename "${ARCHIVE}").sha256"); fi
if [ -z "${MODEL}" ] && [ -f "${ARCHIVE%.tar.gz}.models" ]; then MODEL="$(head -n1 "${ARCHIVE%.tar.gz}.models")"; fi

echo "Starting the Ollama container..."
docker compose --profile ollama up -d ollama
for _ in $(seq 1 60); do docker compose exec -T ollama ollama list >/dev/null 2>&1 && break; sleep 1; done

echo "Copying models into the Ollama volume (this can take a few minutes for large models)..."
docker compose exec -T ollama tar -C /root/.ollama -xzf - < "${ARCHIVE}"
docker compose exec -T ollama ollama list

if [ "${CONFIGURE}" = "1" ] && [ -n "${MODEL}" ]; then
  echo "Configuring the word processor to use ${MODEL} ..."
  docker compose exec -T backend python manage.py configure_ai --provider ollama --model "${MODEL}" \
    --url http://ollama:11434 --check || {
      echo "The connection test failed. The model may still be loading; retry with:" >&2
      echo "  docker compose exec backend python manage.py configure_ai --check" >&2
      exit 1; }
fi
echo "Done. Remember to start the stack with '--profile ollama' (or set COMPOSE_PROFILES=ollama in .env)."
