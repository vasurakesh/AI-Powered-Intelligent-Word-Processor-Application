#!/usr/bin/env bash
# Build ONE self-contained package for an air-gapped server. Run on a machine WITH internet access.
#
#   ./scripts/offline-build.sh [--with-ollama] [--with-languagetool] [--with-libretranslate] [--model NAME ...]
#                              [--speech-model NAME]
#
#   --with-*       also pack those optional service images
#   --model NAME   also pack an Ollama model (e.g. --model qwen2.5:14b); repeatable
#   --speech-model NAME  Vosk dictation model built into the backend image (default: VOSK_MODEL in .env,
#                  else vosk-model-small-en-in-0.4; e.g. vosk-model-en-in-0.5 for higher accuracy; none = skip)
#
# Output: dist/wordai-offline-<tag>.tar.gz (+ .sha256). Copy that one file to the offline server, then:
#
#   tar -xzf wordai-offline-<tag>.tar.gz && cd wordai-offline-<tag>
#   sudo ./install.sh --port 8088
#
# Needs only Docker with the compose plugin on both machines.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
set -a; [ -f .env ] && . ./.env; set +a
TAG="${IMAGE_TAG:-1.0.0}"

bundle_args=()
models=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --with-ollama|--with-languagetool|--with-libretranslate) bundle_args+=("$1") ;;
    --model) [ "$#" -ge 2 ] || { echo "--model needs a name" >&2; exit 1; }; models+=("$2"); shift ;;
    --speech-model) [ "$#" -ge 2 ] || { echo "--speech-model needs a name" >&2; exit 1; }; export VOSK_MODEL="$2" SPEECH_MODEL_OVERRIDE="$2"; shift ;;
    -h|--help) sed -n '2,18p' "$0"; exit 0 ;;
    *) echo "Unknown option $1" >&2; exit 1 ;;
  esac
  shift
done

command -v docker >/dev/null || { echo "Docker is required" >&2; exit 1; }
docker compose version >/dev/null || { echo "The Docker compose plugin is required" >&2; exit 1; }

echo "==> Building and saving images"
./scripts/offline-bundle.sh "${bundle_args[@]}"

NAME="wordai-offline-${TAG}"
STAGE="dist/${NAME}"
rm -rf "${STAGE}"
mkdir -p "${STAGE}/dist" "${STAGE}/scripts"

cp docker-compose.yml .env.example "${STAGE}/"
# The compose file names build contexts; empty folders keep `docker compose` happy without sources.
mkdir -p "${STAGE}/backend" "${STAGE}/frontend" "${STAGE}/nginx"
cp scripts/offline-load.sh scripts/backup.sh scripts/restore.sh \
   scripts/ollama-import-model.sh scripts/ollama-import-gguf.sh "${STAGE}/scripts/"
cp scripts/offline-install.sh "${STAGE}/install.sh"
mv "dist/wordai-images-${TAG}.tar.gz" "dist/wordai-images-${TAG}.tar.gz.sha256" "${STAGE}/dist/"

if [ "${#models[@]}" -gt 0 ]; then
  echo "==> Downloading Ollama models: ${models[*]}"
  ./scripts/ollama-export-model.sh "${models[@]}"
  label="$(printf '%s-' "${models[@]}" | tr ':/' '__' | sed 's/-$//')"
  mv "dist/ollama-models-${label}.tar.gz" "dist/ollama-models-${label}.tar.gz.sha256" \
     "dist/ollama-models-${label}.models" "${STAGE}/dist/"
fi

cat > "${STAGE}/INSTALL.txt" <<EOF
WordAI ${TAG} - offline installation

  sudo ./install.sh --port 8088                  # load images, create .env, start
  sudo ./install.sh --port 8088 --ollama-url http://host.docker.internal:11434 --model qwen2.5:14b

Run ./install.sh --help for all options. Upgrading: unpack the new package next to the old one,
copy the old .env into it, and run ./install.sh again (data is kept in Docker volumes).
EOF

chmod +x "${STAGE}/install.sh" "${STAGE}"/scripts/*.sh
OUT="dist/${NAME}.tar.gz"
echo "==> Packing ${OUT}"
tar -C dist -czf "${OUT}" "${NAME}"
rm -rf "${STAGE}"
(cd dist && sha256sum "${NAME}.tar.gz" > "${NAME}.tar.gz.sha256")
echo
echo "Done: ${OUT} ($(du -h "${OUT}" | cut -f1))"
echo "Copy ${OUT} (and ${OUT}.sha256) to the offline server, then:"
echo "  sha256sum -c ${NAME}.tar.gz.sha256"
echo "  tar -xzf ${NAME}.tar.gz && cd ${NAME} && sudo ./install.sh --port 8088"
