#!/usr/bin/env bash
# Install or upgrade WordAI on an air-gapped server from the package made by scripts/offline-build.sh.
# Shipped inside the package as ./install.sh. Needs Docker with the compose plugin; no internet.
#
#   sudo ./install.sh [options]
#
#   --port N           host port for the web site (default: HTTP_PORT in .env, else 80)
#   --https-port N     host port for HTTPS (default: HTTPS_PORT in .env, else 8443). Browsers allow the
#                      microphone for dictation only over HTTPS; a self-signed certificate is made for you
#   --host NAME        extra host name or IP users type in the browser (repeatable); the server's
#                      own host name and IP addresses are added automatically
#   --ollama-url URL   use an Ollama server, e.g. http://host.docker.internal:11434 (Ollama on this host)
#                      or http://ollama:11434 (Ollama container from this package, --with-ollama build)
#   --model NAME       model to use with --ollama-url, e.g. qwen2.5:14b
#   --fast-model NAME  smaller model for live grammar checks and predictions, e.g. qwen3:8b
#   --demo             load demo users and sample documents
#   --no-start         load images and write .env only
set -euo pipefail

cd "$(dirname "$0")"
PORT="" HTTPS_PORT_ARG="" OLLAMA_URL="" MODEL="" FAST_MODEL="" DEMO=false START=true
hosts=()
while [ "$#" -gt 0 ]; do
  case "$1" in
    --port) PORT="${2:?--port needs a number}"; shift ;;
    --https-port) HTTPS_PORT_ARG="${2:?--https-port needs a number}"; shift ;;
    --host) hosts+=("${2:?--host needs a name}"); shift ;;
    --ollama-url) OLLAMA_URL="${2:?--ollama-url needs a URL}"; shift ;;
    --model) MODEL="${2:?--model needs a name}"; shift ;;
    --fast-model) FAST_MODEL="${2:?--fast-model needs a name}"; shift ;;
    --demo) DEMO=true ;;
    --no-start) START=false ;;
    -h|--help) sed -n '2,17p' "$0"; exit 0 ;;
    *) echo "Unknown option $1 (see --help)" >&2; exit 1 ;;
  esac
  shift
done

say() { printf '\n==> %s\n' "$*"; }
die() { echo "ERROR: $*" >&2; exit 1; }
verify() {  # verify FILE against FILE.sha256 if present (path inside the .sha256 file is ignored)
  [ -f "$1.sha256" ] || return 0
  [ "$(awk '{print $1; exit}' "$1.sha256")" = "$(sha256sum "$1" | awk '{print $1}')" ] \
    || die "Checksum mismatch for $1: the copy is damaged. Copy it again."
  echo "$1: checksum OK"
}
rand() { od -An -tx1 -N"$1" /dev/urandom | tr -d ' \n'; }
get_env() { awk -F= -v k="$1" '$1==k { sub(/^[^=]*=/, ""); v=$0 } END { print v }' .env; }
set_env() {  # set_env KEY VALUE  (replaces the line or appends it; safe for any characters)
  K="$1" V="$2" awk -F= 'BEGIN { k=ENVIRON["K"]; v=ENVIRON["V"] }
    $1==k { print k "=" v; done=1; next } { print } END { if (!done) print k "=" v }' .env > .env.tmp
  cat .env.tmp > .env && rm -f .env.tmp
}

command -v docker >/dev/null || die "Docker is not installed. Install Docker Engine and the compose plugin from offline packages first."
docker info >/dev/null 2>&1 || die "Cannot talk to Docker. Start it (systemctl start docker) or run this with sudo."
docker compose version >/dev/null 2>&1 || die "The Docker compose plugin (docker compose) is missing."
[ -n "${PORT}" ] && ! [[ "${PORT}" =~ ^[0-9]+$ ]] && die "--port must be a number"
[ -n "${HTTPS_PORT_ARG}" ] && ! [[ "${HTTPS_PORT_ARG}" =~ ^[0-9]+$ ]] && die "--https-port must be a number"

# --- 1. Images ---------------------------------------------------------------
say "Loading images"
shopt -s nullglob
bundles=(dist/wordai-images-*.tar.gz)
[ "${#bundles[@]}" -gt 0 ] || die "No dist/wordai-images-*.tar.gz in $(pwd). Run this from the unpacked package."
for b in "${bundles[@]}"; do
  verify "${b}"
  gunzip -c "${b}" | docker load
done

# --- 2. Configuration --------------------------------------------------------
# A database volume from an earlier install needs the .env (passwords) it was created with. A fresh .env
# would generate a new POSTGRES_PASSWORD and the backend would fail with "password authentication failed".
if [ ! -f .env ] && docker volume inspect wordai_pgdata >/dev/null 2>&1; then
  say "Found an existing WordAI installation (Docker volume wordai_pgdata)"
  previous=""
  for f in ../*/.env; do
    [ -f "${f}" ] && grep -qx 'COMPOSE_PROJECT_NAME=wordai' "${f}" || continue
    if [ -z "${previous}" ] || [ "${f}" -nt "${previous}" ]; then previous="${f}"; fi
  done
  if [ -n "${previous}" ]; then
    cp "${previous}" .env
    chmod 600 .env
    echo "Reusing the settings and passwords of the earlier install: $(cd "$(dirname "${previous}")" && pwd)/.env"
  else
    die "No .env here, but this server already has WordAI data. Copy the .env from the folder of the earlier
       install into $(pwd) and run ./install.sh again, e.g.:
         cp /path/to/wordai-offline-<old>/.env $(pwd)/
       (Only to start over with an EMPTY database, deleting all documents and users:
         docker compose down && docker volume rm wordai_pgdata wordai_redisdata wordai_documents)"
  fi
fi

NEW_ENV=false
if [ ! -f .env ]; then
  say "Creating .env with generated passwords"
  cp .env.example .env
  chmod 600 .env
  NEW_ENV=true
  set_env DJANGO_SECRET_KEY "$(rand 40)"
  set_env SETTINGS_ENCRYPTION_KEY "$(rand 32)"
  set_env POSTGRES_PASSWORD "$(rand 20)"
  set_env ADMIN_PASSWORD "Wa-$(rand 9)"
  set_env LOAD_DEMO_DATA false
  # Fixed project name: volumes stay the same when a newer package is unpacked into another folder.
  set_env COMPOSE_PROJECT_NAME wordai

  names=(localhost 127.0.0.1 backend "$(hostname)")
  for ip in $(hostname -I 2>/dev/null || true); do
    case "${ip}" in *:*|172.1[7-9].*|172.2[0-9].*|172.3[01].*) ;; *) names+=("${ip}") ;; esac
  done
  names+=("${hosts[@]}")
  set_env DJANGO_ALLOWED_HOSTS "$(printf '%s\n' "${names[@]}" | awk 'NF && !seen[$0]++' | paste -sd, -)"
  set_env DJANGO_CSRF_TRUSTED_ORIGINS ""
else
  echo ".env already exists; keeping it (upgrade). Only the options you passed are changed."
  if [ "${#hosts[@]}" -gt 0 ]; then
    cur="$(get_env DJANGO_ALLOWED_HOSTS)"
    set_env DJANGO_ALLOWED_HOSTS "$(printf '%s\n' "${cur//,/$'\n'}" "${hosts[@]}" | awk 'NF && !seen[$0]++' | paste -sd, -)"
  fi
fi
grep -q 'CHANGE-ME' .env && die ".env still contains CHANGE-ME values. Edit .env and run ./install.sh again."
[ -n "${PORT}" ] && set_env HTTP_PORT "${PORT}"
${DEMO} && set_env LOAD_DEMO_DATA true
PORT="$(get_env HTTP_PORT)"; PORT="${PORT:-80}"
[ -n "${HTTPS_PORT_ARG}" ] && set_env HTTPS_PORT "${HTTPS_PORT_ARG}"
HTTPS_PORT="$(get_env HTTPS_PORT)"
if [ -z "${HTTPS_PORT}" ]; then HTTPS_PORT=8443; set_env HTTPS_PORT "${HTTPS_PORT}"; fi
# The HTTPS certificate covers every name/IP users may type (all allowed hosts except the internal "backend").
set_env TLS_HOSTS "$(get_env DJANGO_ALLOWED_HOSTS | tr ',' '\n' | grep -vx 'backend' | paste -sd, -)"

if [ -n "${OLLAMA_URL}" ]; then
  set_env AI_PROVIDER ollama
  set_env AI_LOCAL_SERVER_URL "${OLLAMA_URL}"
  [ -n "${MODEL}" ] && set_env AI_MODEL "${MODEL}"
  case "${OLLAMA_URL}" in
    http://ollama:*) set_env COMPOSE_PROFILES ollama ;;
  esac
fi

# The ports must be free, unless it is our own nginx from an earlier install.
ours_running=false
docker compose ps --status running nginx 2>/dev/null | grep -q nginx && ours_running=true
if (exec 3<>"/dev/tcp/127.0.0.1/${PORT}") 2>/dev/null && ! ${ours_running}; then
  die "Port ${PORT} is already in use on this server. Choose another one with --port."
fi
if (exec 3<>"/dev/tcp/127.0.0.1/${HTTPS_PORT}") 2>/dev/null; then
  if ! ${ours_running} || ! docker compose port nginx 443 2>/dev/null | grep -q ":${HTTPS_PORT}\$"; then
    die "Port ${HTTPS_PORT} is already in use on this server. Choose another one with --https-port."
  fi
fi

if ! ${START}; then
  echo "Images loaded and .env written. Start later with: docker compose up -d --no-build --pull never"
  exit 0
fi

# --- 3. Start ----------------------------------------------------------------
say "Starting the stack on ports ${PORT} (HTTP) and ${HTTPS_PORT} (HTTPS)"
docker compose up -d --no-build --pull never --remove-orphans

printf 'Waiting for the backend to become healthy'
for _ in $(seq 1 90); do
  state="$(docker inspect -f '{{.State.Health.Status}}' "$(docker compose ps -q backend)" 2>/dev/null || true)"
  [ "${state}" = healthy ] && break
  printf '.'; sleep 2
done
echo
[ "${state:-}" = healthy ] || { docker compose ps; docker compose logs --tail 40 backend; die "The backend did not become healthy."; }

# --- 4. Optional Ollama models shipped in the package -------------------------
for m in dist/ollama-models-*.tar.gz; do
  say "Importing Ollama models from ${m}"
  if [[ "${OLLAMA_URL}" == http://ollama:* ]]; then
    ./scripts/ollama-import-model.sh "${m}" --no-configure
  elif [ -d /usr/share/ollama/.ollama ]; then
    verify "${m}"
    tar -C /usr/share/ollama/.ollama -xzf "${m}"
    chown -R ollama:ollama /usr/share/ollama/.ollama/models 2>/dev/null || true
    systemctl restart ollama 2>/dev/null || true
    sleep 3
  else
    echo "No Ollama found on this host; skipped. Import later with scripts/ollama-import-model.sh."
  fi
done

if [ -n "${OLLAMA_URL}" ]; then
  say "Connecting the AI to ${OLLAMA_URL}"
  args=(--provider ollama --url "${OLLAMA_URL}")
  [ -n "${MODEL}" ] && args+=(--model "${MODEL}")
  [ -n "${FAST_MODEL}" ] && args+=(--fast-model "${FAST_MODEL}")
  docker compose exec -T backend python manage.py configure_ai "${args[@]}"
  docker compose exec -T backend python manage.py configure_ai --check \
    || echo "WARNING: the AI server did not answer. The built-in offline engines keep working; see README 'Adding a local language model'."
fi

# --- 5. Summary --------------------------------------------------------------
ip="$(hostname -I 2>/dev/null | awk '{print $1}')"
say "WordAI is running"
echo "  Open:      http://${ip:-<server-ip>}:${PORT}"
echo "  HTTPS:     https://${ip:-<server-ip>}:${HTTPS_PORT}   (needed for dictation; accept the certificate warning once)"
echo "  Sign in:   $(get_env ADMIN_USERNAME)"
if ${NEW_ENV}; then
  echo "  Password:  $(get_env ADMIN_PASSWORD)   (also in .env; change it after the first sign-in)"
fi
echo "  Status:    docker compose ps        Logs: docker compose logs -f backend"
