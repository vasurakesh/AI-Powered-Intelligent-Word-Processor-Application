#!/usr/bin/env bash
# Build every image on a machine WITH internet access and pack them for the offline server.
#
#   ./scripts/offline-bundle.sh [--with-ollama] [--with-languagetool] [--with-libretranslate]
#
# Produces dist/wordai-images-<tag>.tar.gz. Copy it together with this repository (or just
# docker-compose.yml, .env.example and scripts/) to the offline server and run scripts/offline-load.sh.
set -euo pipefail

cd "$(dirname "$0")/.."
# shellcheck disable=SC1091
set -a; [ -f .env ] && . ./.env; set +a
# offline-build.sh --speech-model wins over VOSK_MODEL in .env
[ -n "${SPEECH_MODEL_OVERRIDE:-}" ] && export VOSK_MODEL="${SPEECH_MODEL_OVERRIDE}"
PREFIX="${IMAGE_PREFIX:-wordai}"
TAG="${IMAGE_TAG:-1.0.0}"

images=("${PREFIX}/backend:${TAG}" "${PREFIX}/frontend:${TAG}" "${PREFIX}/nginx:${TAG}" "postgres:17-alpine" "redis:7-alpine")
for arg in "$@"; do
  case "${arg}" in
    --with-ollama) images+=("ollama/ollama:${OLLAMA_TAG:-latest}") ;;
    --with-languagetool) images+=("erikvl87/languagetool:${LANGUAGETOOL_TAG:-latest}") ;;
    --with-libretranslate) images+=("libretranslate/libretranslate:${LIBRETRANSLATE_TAG:-latest}") ;;
    *) echo "Unknown option ${arg}" >&2; exit 1 ;;
  esac
done

echo "Building application images..."
IMAGE_PREFIX="${PREFIX}" IMAGE_TAG="${TAG}" docker compose build --pull

for image in "${images[@]}"; do
  case "${image}" in
    "${PREFIX}"/*) ;;
    *) docker pull "${image}" ;;
  esac
done

mkdir -p dist
OUT="dist/wordai-images-${TAG}.tar.gz"
echo "Saving ${#images[@]} images to ${OUT}..."
docker save "${images[@]}" | gzip > "${OUT}"
sha256sum "${OUT}" > "${OUT}.sha256"
echo "Done: ${OUT} ($(du -h "${OUT}" | cut -f1))"
