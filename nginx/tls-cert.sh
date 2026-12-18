#!/bin/sh
# Creates a self-signed certificate for the HTTPS server on first start, so the site works over HTTPS
# (needed for the microphone / dictation) without any internet access. Put your own server.crt and
# server.key into /etc/nginx/certs (the "certs" volume) to use a company certificate instead.
#
# TLS_HOSTS: comma-separated host names and IP addresses users type in the browser. The certificate is
# made again when this list changes (only for certificates this script made).
set -eu
DIR=/etc/nginx/certs
mkdir -p "${DIR}"
HOSTS="${TLS_HOSTS:-localhost}"
SAN="DNS:localhost,IP:127.0.0.1"
OLDIFS="${IFS}"; IFS=','
for h in ${HOSTS}; do
  h="$(echo "${h}" | tr -d ' ')"
  [ -z "${h}" ] && continue
  case "${h}" in
    localhost|127.0.0.1) ;;
    *[!0-9.]*) SAN="${SAN},DNS:${h}" ;;
    *) SAN="${SAN},IP:${h}" ;;
  esac
done
IFS="${OLDIFS}"

if [ -f "${DIR}/server.crt" ] && [ -f "${DIR}/server.key" ]; then
  # Keep a certificate the administrator provided, and ours while the host list is unchanged.
  [ -f "${DIR}/.self-signed" ] || exit 0
  [ "$(cat "${DIR}/.self-signed")" = "${SAN}" ] && exit 0
fi

echo "15-tls-cert.sh: creating a self-signed certificate for ${SAN}"
openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -sha256 \
  -keyout "${DIR}/server.key" -out "${DIR}/server.crt" \
  -subj "/CN=WordAI" -addext "subjectAltName=${SAN}" >/dev/null 2>&1
chmod 600 "${DIR}/server.key"
echo "${SAN}" > "${DIR}/.self-signed"
