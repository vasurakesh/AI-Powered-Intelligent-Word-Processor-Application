"""Offline dictation: engine selection, pause detection for Whisper, and the /ws/speech/ stream."""
import math
import os
import struct
from pathlib import Path

import pytest
from channels.testing import WebsocketCommunicator

from apps.ai import speech
from apps.ai.consumers import SpeechConsumer


def tone(seconds: float, amplitude: int = 6000) -> bytes:
    n = int(seconds * speech.SAMPLE_RATE)
    return struct.pack(f"<{n}h", *(int(amplitude * math.sin(2 * math.pi * 300 * i / speech.SAMPLE_RATE)) for i in range(n)))


def silence(seconds: float) -> bytes:
    return b"\x00\x00" * int(seconds * speech.SAMPLE_RATE)


def test_status_without_model(client, settings, tmp_path):
    settings.SPEECH_ENGINE = "vosk"
    settings.VOSK_MODEL_PATH = str(tmp_path / "missing")
    data = client.get("/api/ai/speech/").json()
    assert data["engine"] == "vosk" and data["available"] is False
    assert "model" in data["detail"]


def test_status_finds_unzipped_model_folder(client, settings, tmp_path):
    (tmp_path / "vosk-model-small-en-in-0.4" / "am").mkdir(parents=True)
    settings.SPEECH_ENGINE = "vosk"
    settings.VOSK_MODEL_PATH = str(tmp_path)
    data = client.get("/api/ai/speech/").json()
    assert data["available"] is True and data["model"] == "vosk-model-small-en-in-0.4"


def test_status_requires_login(db):
    from rest_framework.test import APIClient

    assert APIClient().get("/api/ai/speech/").status_code in {401, 403}


def test_off_and_public_whisper_url_rejected(settings):
    settings.SPEECH_ENGINE = "off"
    assert speech.status()["available"] is False
    settings.SPEECH_ENGINE = "whisper"
    settings.SPEECH_WHISPER_URL = "https://api.openai.com/v1"
    settings.AI_ALLOW_EXTERNAL_ENDPOINTS = False
    status = speech.status()
    assert status["available"] is False and "offline" in status["detail"]
    settings.SPEECH_WHISPER_URL = "http://host.docker.internal:8001/v1"
    assert speech.whisper_url() == "http://host.docker.internal:8001/v1/audio/transcriptions"
    settings.SPEECH_WHISPER_URL = "http://whisper:8000"
    assert speech.whisper_url() == "http://whisper:8000/v1/audio/transcriptions"


def test_whisper_session_cuts_at_pauses(settings):
    settings.SPEECH_WHISPER_URL = "http://whisper:8000"
    heard = []

    def fake_transcribe(pcm):
        heard.append(len(pcm) / speech.BYTES_PER_SECOND)
        return f"utterance {len(heard)}"

    session = speech.WhisperSession(transcribe=fake_transcribe)
    events = []
    audio = silence(0.5) + tone(1.0) + silence(1.0) + tone(0.8) + silence(0.2)
    for i in range(0, len(audio), 3200):
        events += session.accept(audio[i:i + 3200])
    events += session.finish()
    finals = [e["text"] for e in events if e["type"] == "final"]
    assert finals == ["utterance 1", "utterance 2"]
    assert 1.0 <= heard[0] <= 2.2


def test_whisper_session_ignores_clicks(settings):
    settings.SPEECH_WHISPER_URL = "http://whisper:8000"
    session = speech.WhisperSession(transcribe=lambda pcm: pytest.fail("short noise must not be transcribed"))
    events = session.accept(silence(0.3) + tone(0.1) + silence(1.0))
    assert not [e for e in events if e["type"] == "final"]


class FakeSession:
    streaming = True

    def __init__(self):
        self.received = 0

    def accept(self, pcm):
        self.received += len(pcm)
        return [{"type": "partial", "text": "hello"}]

    def finish(self):
        return [{"type": "final", "text": "hello world"}]


async def _connect(user):
    communicator = WebsocketCommunicator(SpeechConsumer.as_asgi(), "/ws/speech/")
    communicator.scope["user"] = user
    connected, _ = await communicator.connect()
    return communicator, connected


@pytest.mark.django_db(transaction=True)
async def test_speech_socket_stream(user, monkeypatch):
    monkeypatch.setattr(speech, "create_session", FakeSession)
    communicator, connected = await _connect(user)
    assert connected
    await communicator.send_json_to({"type": "start"})
    assert (await communicator.receive_json_from())["type"] == "ready"
    await communicator.send_to(bytes_data=silence(0.2))
    assert await communicator.receive_json_from() == {"type": "partial", "text": "hello"}
    await communicator.send_json_to({"type": "stop"})
    assert await communicator.receive_json_from() == {"type": "final", "text": "hello world"}
    assert (await communicator.receive_json_from())["type"] == "stopped"
    assert SpeechConsumer.active_sessions == 0
    await communicator.disconnect()


@pytest.mark.django_db(transaction=True)
async def test_speech_socket_rejects_anonymous():
    from django.contrib.auth.models import AnonymousUser

    communicator, connected = await _connect(AnonymousUser())
    assert not connected


@pytest.mark.django_db(transaction=True)
async def test_speech_socket_reports_missing_model(user, settings, tmp_path):
    settings.SPEECH_ENGINE = "vosk"
    settings.VOSK_MODEL_PATH = str(tmp_path)
    communicator, _ = await _connect(user)
    await communicator.send_json_to({"type": "start"})
    reply = await communicator.receive_json_from()
    assert reply["type"] == "error" and reply["code"] == "not_configured"
    assert SpeechConsumer.active_sessions == 0
    await communicator.disconnect()


@pytest.mark.django_db(transaction=True)
async def test_speech_socket_session_limit(user, settings, monkeypatch):
    monkeypatch.setattr(speech, "create_session", FakeSession)
    settings.SPEECH_MAX_SESSIONS = 1
    first, _ = await _connect(user)
    await first.send_json_to({"type": "start"})
    assert (await first.receive_json_from())["type"] == "ready"
    second, _ = await _connect(user)
    await second.send_json_to({"type": "start"})
    assert (await second.receive_json_from())["code"] == "busy"
    await first.disconnect()
    await second.disconnect()
    assert SpeechConsumer.active_sessions == 0


@pytest.mark.skipif(not os.environ.get("VOSK_TEST_MODEL"), reason="set VOSK_TEST_MODEL to an unzipped Vosk model")
def test_real_vosk_model(settings):  # pragma: no cover - needs a downloaded model
    settings.SPEECH_ENGINE = "vosk"
    settings.VOSK_MODEL_PATH = os.environ["VOSK_TEST_MODEL"]
    audio = Path(os.environ.get("VOSK_TEST_AUDIO", "")).read_bytes() if os.environ.get("VOSK_TEST_AUDIO") else silence(1)
    session = speech.create_session()
    events = []
    for i in range(0, len(audio), 8000):
        events += session.accept(audio[i:i + 8000])
    events += session.finish()
    assert all(e["type"] in {"partial", "final"} for e in events)
