"""Offline speech-to-text for dictation.

The browser records the microphone, converts it to 16 kHz mono 16-bit PCM and streams it over the
``/ws/speech/`` WebSocket. Nothing leaves the server:

* ``vosk`` (default) - Kaldi models run inside the backend on the CPU. Streams partial words while
  the user speaks, so text appears almost immediately. The model is a folder baked into the image
  at build time (``VOSK_MODEL`` build argument) or mounted at ``VOSK_MODEL_PATH``.
* ``whisper`` - utterances (split on pauses) are sent to a Whisper server on the local network with an
  OpenAI-compatible ``/v1/audio/transcriptions`` endpoint (faster-whisper-server/speaches, whisper.cpp
  server, vLLM serving a Whisper model). More accurate, especially with accents and names, and it adds
  punctuation itself, but text appears only after each pause.
* ``off`` - dictation disabled.

Spoken commands ("comma", "full stop", "new paragraph", ...) are applied in the browser, so they work
the same with either engine.
"""
from __future__ import annotations

import io
import json
import logging
import math
import threading
import wave
from array import array
from pathlib import Path

from django.conf import settings

from .netguard import EndpointNotAllowed, validate_local_endpoint

logger = logging.getLogger("apps.ai")

SAMPLE_RATE = 16000
BYTES_PER_SECOND = SAMPLE_RATE * 2


class SpeechError(Exception):
    def __init__(self, message: str, code: str = "speech_error"):
        super().__init__(message)
        self.code = code


def engine_name() -> str:
    return (getattr(settings, "SPEECH_ENGINE", "vosk") or "off").strip().lower()


# --------------------------------------------------------------------------- Vosk

_model_lock = threading.Lock()
_vosk_model = None
_vosk_model_path: str | None = None


def _vosk_model_dir() -> Path | None:
    """The configured model folder, or the single model folder inside it (an unzipped download)."""
    root = Path(settings.VOSK_MODEL_PATH)
    if not root.is_dir():
        return None
    if (root / "am").is_dir() or (root / "conf").is_dir():
        return root
    children = [p for p in sorted(root.iterdir()) if p.is_dir() and ((p / "am").is_dir() or (p / "conf").is_dir())]
    return children[0] if children else None


def get_vosk_model():
    global _vosk_model, _vosk_model_path
    directory = _vosk_model_dir()
    if directory is None:
        raise SpeechError(
            f"No speech model found in {settings.VOSK_MODEL_PATH}. Rebuild the backend image with the VOSK_MODEL "
            "build argument or mount an unzipped Vosk model there.", "not_configured")
    with _model_lock:
        if _vosk_model is None or _vosk_model_path != str(directory):
            try:
                import vosk
            except ImportError as exc:  # pragma: no cover - vosk is in requirements.txt
                raise SpeechError("The vosk package is not installed on the server.", "not_configured") from exc
            vosk.SetLogLevel(-1)
            logger.info("Loading speech model %s", directory)
            _vosk_model = vosk.Model(str(directory))
            _vosk_model_path = str(directory)
    return _vosk_model


class VoskSession:
    """Streaming recogniser: partial text while speaking, final text at each pause."""

    streaming = True

    def __init__(self):
        import vosk

        self.recognizer = vosk.KaldiRecognizer(get_vosk_model(), SAMPLE_RATE)
        self._last_partial = ""

    def accept(self, pcm: bytes) -> list[dict]:
        if self.recognizer.AcceptWaveform(pcm):
            self._last_partial = ""
            text = json.loads(self.recognizer.Result()).get("text", "").strip()
            return [{"type": "final", "text": text}] if text else []
        partial = json.loads(self.recognizer.PartialResult()).get("partial", "").strip()
        if partial != self._last_partial:
            self._last_partial = partial
            return [{"type": "partial", "text": partial}]
        return []

    def finish(self) -> list[dict]:
        text = json.loads(self.recognizer.FinalResult()).get("text", "").strip()
        self._last_partial = ""
        return [{"type": "final", "text": text}] if text else []


# --------------------------------------------------------------------------- Whisper (local server)


def rms(pcm: bytes) -> float:
    samples = array("h")
    samples.frombytes(pcm[: len(pcm) - len(pcm) % 2])
    if not samples:
        return 0.0
    return math.sqrt(sum(s * s for s in samples) / len(samples))


def pcm_to_wav(pcm: bytes) -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(SAMPLE_RATE)
        wav.writeframes(pcm)
    return buffer.getvalue()


def whisper_url() -> str:
    url = (settings.SPEECH_WHISPER_URL or "").strip()
    if not url:
        raise SpeechError("SPEECH_WHISPER_URL is not set on the server.", "not_configured")
    try:
        validate_local_endpoint(url)
    except EndpointNotAllowed as exc:
        raise SpeechError(str(exc), "not_allowed") from exc
    from urllib.parse import urlparse

    if urlparse(url).path in {"", "/"}:
        url = url.rstrip("/") + "/v1/audio/transcriptions"
    elif url.rstrip("/").endswith("/v1"):
        url = url.rstrip("/") + "/audio/transcriptions"
    return url


def whisper_transcribe(pcm: bytes) -> str:
    import httpx

    data = {"model": settings.SPEECH_WHISPER_MODEL or "whisper-1", "response_format": "json"}
    if settings.SPEECH_LANGUAGE:
        data["language"] = settings.SPEECH_LANGUAGE
    try:
        response = httpx.post(whisper_url(), data=data, files={"file": ("speech.wav", pcm_to_wav(pcm), "audio/wav")},
                              timeout=settings.AI_REQUEST_TIMEOUT)
        response.raise_for_status()
    except httpx.HTTPError as exc:
        logger.warning("Whisper transcription failed: %s", exc)
        raise SpeechError("The speech recognition server did not answer.", "unavailable") from exc
    try:
        return str(response.json().get("text", "")).strip()
    except ValueError:
        return response.text.strip()


class WhisperSession:
    """Collects audio, cuts it at pauses (simple energy detector) and transcribes each utterance."""

    streaming = False
    SILENCE_RMS = 450          # 16-bit amplitude; quiet room noise is ~50-300
    PAUSE_SECONDS = 0.7        # this much silence after speech ends an utterance
    MIN_SPEECH_SECONDS = 0.25
    MAX_UTTERANCE_SECONDS = 20
    FRAME_BYTES = BYTES_PER_SECOND // 10  # judge loudness per 100 ms

    def __init__(self, transcribe=whisper_transcribe):
        whisper_url()  # fail early when not configured
        self.transcribe = transcribe
        self.buffer = bytearray()
        self.pending = bytearray()
        self.speech_bytes = 0
        self.silence_bytes = 0
        self.speaking = False

    def accept(self, pcm: bytes) -> list[dict]:
        self.pending.extend(pcm)
        events: list[dict] = []
        while len(self.pending) >= self.FRAME_BYTES:
            frame = bytes(self.pending[: self.FRAME_BYTES])
            del self.pending[: self.FRAME_BYTES]
            events.extend(self._frame(frame))
        return events

    def _frame(self, frame: bytes) -> list[dict]:
        loud = rms(frame) >= self.SILENCE_RMS
        if not self.speaking and not loud:
            # keep a little lead-in so the first syllable is not cut off
            self.buffer = (self.buffer + frame)[-self.FRAME_BYTES * 3:]
            return []
        if not self.speaking:
            self.speaking = True
            self.speech_bytes = self.silence_bytes = 0
            events = [{"type": "partial", "text": "…"}]
        else:
            events = []
        self.buffer.extend(frame)
        if loud:
            self.speech_bytes += len(frame)
            self.silence_bytes = 0
        else:
            self.silence_bytes += len(frame)
        if (self.silence_bytes >= self.PAUSE_SECONDS * BYTES_PER_SECOND
                or len(self.buffer) >= self.MAX_UTTERANCE_SECONDS * BYTES_PER_SECOND):
            events.extend(self._flush())
        return events

    def _flush(self) -> list[dict]:
        audio, speech = bytes(self.buffer), self.speech_bytes
        self.buffer = bytearray()
        self.speaking = False
        self.speech_bytes = self.silence_bytes = 0
        if speech < self.MIN_SPEECH_SECONDS * BYTES_PER_SECOND:
            return [{"type": "partial", "text": ""}]
        text = self.transcribe(audio)
        return [{"type": "final", "text": text}] if text else [{"type": "partial", "text": ""}]

    def finish(self) -> list[dict]:
        self.buffer.extend(self.pending)
        self.pending = bytearray()
        if self.speaking:
            return self._flush()
        return []


# --------------------------------------------------------------------------- public helpers


def create_session():
    engine = engine_name()
    if engine == "vosk":
        return VoskSession()
    if engine == "whisper":
        return WhisperSession()
    raise SpeechError("Dictation is turned off on this server.", "disabled")


def status() -> dict:
    engine = engine_name()
    info = {"engine": engine, "available": False, "streaming": engine == "vosk", "language": settings.SPEECH_LANGUAGE,
            "detail": "", "https_port": settings.PUBLIC_HTTPS_PORT}
    if engine == "vosk":
        directory = _vosk_model_dir()
        info["available"] = directory is not None
        info["model"] = directory.name if directory else ""
        if directory is None:
            info["detail"] = "No offline speech model is installed on the server."
    elif engine == "whisper":
        try:
            whisper_url()
            info["available"] = True
            info["model"] = settings.SPEECH_WHISPER_MODEL
        except SpeechError as exc:
            info["detail"] = str(exc)
    else:
        info["detail"] = "Dictation is turned off on this server."
    return info
