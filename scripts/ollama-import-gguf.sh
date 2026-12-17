#!/usr/bin/env bash
# Register a GGUF model file (e.g. copied from a USB drive) with the offline server's Ollama container.
#
#   ./scripts/ollama-import-gguf.sh /media/usb/Qwen2.5-7B-Instruct-Q4_K_M.gguf qwen2.5-7b-local [--template chatml]
#
# Most instruct GGUF files carry their chat template, so no Modelfile is needed. If replies look broken,
# pass --template chatml|llama3 to set one explicitly.
set -euo pipefail

cd "$(dirname "$0")/.."
GGUF="${1:?Usage: $0 <model.gguf> <name> [--template chatml|llama3] [--no-configure]}"
NAME="${2:?Give the model a name, e.g. qwen2.5-7b-local}"
shift 2
TEMPLATE=""
CONFIGURE=1
while [ "$#" -gt 0 ]; do
  case "$1" in
    --template) TEMPLATE="${2:?--template needs chatml or llama3}"; shift 2 ;;
    --no-configure) CONFIGURE=0; shift ;;
    *) echo "Unknown option $1" >&2; exit 1 ;;
  esac
done
[ -f "${GGUF}" ] || { echo "File not found: ${GGUF}" >&2; exit 1; }

docker compose --profile ollama up -d ollama
for _ in $(seq 1 60); do docker compose exec -T ollama ollama list >/dev/null 2>&1 && break; sleep 1; done

TMP="/root/.ollama/import-$$"
docker compose exec -T ollama mkdir -p "${TMP}"
echo "Copying $(du -h "${GGUF}" | cut -f1) into the container..."
docker compose exec -T ollama sh -c "cat > '${TMP}/model.gguf'" < "${GGUF}"

{
  echo "FROM ${TMP}/model.gguf"
  case "${TEMPLATE}" in
    chatml)
      printf '%s\n' 'TEMPLATE """{{ if .System }}<|im_start|>system' '{{ .System }}<|im_end|>' '{{ end }}<|im_start|>user' '{{ .Prompt }}<|im_end|>' '<|im_start|>assistant' '"""' 'PARAMETER stop "<|im_end|>"' ;;
    llama3)
      printf '%s\n' 'TEMPLATE """{{ if .System }}<|start_header_id|>system<|end_header_id|>' '' '{{ .System }}<|eot_id|>{{ end }}<|start_header_id|>user<|end_header_id|>' '' '{{ .Prompt }}<|eot_id|><|start_header_id|>assistant<|end_header_id|>' '' '"""' 'PARAMETER stop "<|eot_id|>"' ;;
    "") ;;
    *) echo "Unknown template ${TEMPLATE}" >&2; exit 1 ;;
  esac
} | docker compose exec -T ollama sh -c "cat > '${TMP}/Modelfile'"

docker compose exec -T ollama ollama create "${NAME}" -f "${TMP}/Modelfile"
docker compose exec -T ollama rm -rf "${TMP}"
docker compose exec -T ollama ollama list

if [ "${CONFIGURE}" = "1" ]; then
  docker compose exec -T backend python manage.py configure_ai --provider ollama --model "${NAME}" --url http://ollama:11434 --check
fi
