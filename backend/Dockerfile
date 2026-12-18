# syntax=docker/dockerfile:1
# Backend image: Django API (ASGI: HTTP + WebSocket), Celery worker and beat share this image.
FROM python:3.13-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# WeasyPrint (PDF export) needs Pango; the fonts are metric-compatible with Calibri, Cambria, Arial and
# Times New Roman so exported PDFs match the editor without any font downloads at runtime.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b libharfbuzz-subset0 libffi8 shared-mime-info \
        fonts-crosextra-carlito fonts-crosextra-caladea fonts-liberation fonts-dejavu-core \
        curl tini \
    && rm -rf /var/lib/apt/lists/*

RUN groupadd --system app && useradd --system --gid app --home-dir /app --shell /usr/sbin/nologin app
WORKDIR /app

COPY requirements.txt .
RUN pip install -r requirements.txt

# Offline dictation model (Vosk). Downloaded here, on the machine that builds the image, so the offline
# server never needs the internet. Choose another model with the VOSK_MODEL build argument (names at
# https://alphacephei.com/vosk/models, e.g. vosk-model-en-in-0.5 = larger, more accurate Indian English,
# vosk-model-en-us-0.22-lgraph = US English), or VOSK_MODEL=none to put an unzipped model into
# backend/speech-models/vosk/ yourself before building.
ARG VOSK_MODEL=vosk-model-small-en-in-0.4
ARG VOSK_MODEL_URL=https://alphacephei.com/vosk/models/${VOSK_MODEL}.zip
RUN if [ -n "${VOSK_MODEL}" ] && [ "${VOSK_MODEL}" != "none" ]; then \
        mkdir -p /app/speech-models/vosk \
        && (curl -fsSL --retry 3 -o /tmp/model.zip "${VOSK_MODEL_URL}" \
            || { echo "Could not download the speech model ${VOSK_MODEL_URL}. Build with --build-arg VOSK_MODEL=none to skip it." >&2; exit 1; }) \
        && python -m zipfile -e /tmp/model.zip /app/speech-models/vosk/ \
        && rm -f /tmp/model.zip; \
    fi

COPY . .
# Strip Windows line endings (CRLF) in case the repository was checked out on Windows. The speech model is
# left owned by root (read-only for the app, and chown would copy it into another image layer).
RUN sed -i 's/\r$//' docker/entrypoint.sh \
    && chmod +x docker/entrypoint.sh \
    && mkdir -p /data/documents /app/staticfiles \
    && chown -R app:app /data \
    && find /app -path /app/speech-models -prune -o -exec chown app:app {} +

ENV DOCUMENT_STORAGE_ROOT=/data/documents \
    STATIC_ROOT=/app/staticfiles \
    DJANGO_SETTINGS_MODULE=config.settings

USER app
EXPOSE 8000
VOLUME ["/data/documents"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=40s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health/ || exit 1

ENTRYPOINT ["/usr/bin/tini", "--", "/bin/sh", "/app/docker/entrypoint.sh"]
CMD ["web"]
