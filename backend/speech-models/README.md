# Offline speech models

The backend image downloads a Vosk model into `/app/speech-models/vosk/` while it is built (build
argument `VOSK_MODEL`, default `vosk-model-small-en-in-0.4`). To use a model you downloaded yourself,
unzip it into `backend/speech-models/vosk/` and build with `VOSK_MODEL=none` in `.env`.

Model folders here are not committed (see `.gitignore`).
