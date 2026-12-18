#!/usr/bin/env bash
# Download one or more Ollama models on a machine WITH internet access and pack them for the offline server.
#
#   ./scripts/ollama-export-model.sh llama3.2:3b [qwen2.5:7b ...]
#
# Writes dist/ollama-models-<names>.tar.gz (+ .sha256). Copy it to the offline server and run
#   ./scripts/ollama-import-model.sh dist/ollama-models-<names>.tar.gz
# Only Docker is needed here; the models are fetched by a temporary Ollama container.
set -euo pipefail

cd "$(dirname "$0")/.."
[ "$#" -ge 1 ] || { echo "Usage: $0 <model> [model ...]   e.g. $0 llama3.2:3b" >&2; exit 1; }

IMAGE="ollama/ollama:${OLLAMA_TAG:-latest}"
NAME="wordai-ollama-export-$$"
VOLUME="${NAME}-data"
cleanup() { docker rm -f "${NAME}" >/dev/null 2>&1 || true; docker volume rm "${VOLUME}" >/dev/null 2>&1 || true; }
trap cleanup EXIT

docker volume create "${VOLUME}" >/dev/null
docker run -d --name "${NAME}" -v "${VOLUME}:/root/.ollama" "${IMAGE}" >/dev/null
echo "Waiting for the temporary Ollama server..."
for _ in $(seq 1 30); do docker exec "${NAME}" ollama list >/dev/null 2>&1 && break; sleep 1; done

for model in "$@"; do
  echo "Downloading ${model} ..."
  docker exec "${NAME}" ollama pull "${model}"
done
docker exec "${NAME}" ollama list

mkdir -p dist
label="$(printf '%s-' "$@" | tr ':/' '__' | sed 's/-$//')"
OUT="dist/ollama-models-${label}.tar.gz"
echo "Packing models into ${OUT} ..."
docker exec "${NAME}" tar -C /root/.ollama -czf - models > "${OUT}"
(cd dist && sha256sum "$(basename "${OUT}")" > "$(basename "${OUT}").sha256")
printf '%s\n' "$@" > "${OUT%.tar.gz}.models"
echo "Done: ${OUT} ($(du -h "${OUT}" | cut -f1))"
