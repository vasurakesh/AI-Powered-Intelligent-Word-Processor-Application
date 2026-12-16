#!/usr/bin/env bash
# Load the image bundle on the offline server, then start the stack without building or pulling.
#
#   ./scripts/offline-load.sh dist/wordai-images-1.0.0.tar.gz
set -euo pipefail

cd "$(dirname "$0")/.."
BUNDLE="${1:?Usage: offline-load.sh <bundle.tar.gz>}"
if [ -f "${BUNDLE}.sha256" ]; then sha256sum -c "${BUNDLE}.sha256"; fi

gunzip -c "${BUNDLE}" | docker load

if [ ! -f .env ]; then
  cp .env.example .env
  echo "Created .env from .env.example. Edit the CHANGE ME values, then run:"
  echo "  docker compose up -d --no-build --pull never"
  exit 0
fi
docker compose up -d --no-build --pull never
docker compose ps
