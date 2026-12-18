"""Streaming assistant answers, long-document chunking and the separate fast model."""
import itertools
import json

import httpx
import pytest
from channels.db import database_sync_to_async
from channels.testing import WebsocketCommunicator
from django.core.cache import cache

from apps.ai.consumers import AIConsumer
from apps.ai.service import AIService, split_for_assist
from apps.common.models import SETTINGS_CACHE_KEY, ApplicationSettings


def _mock_ollama(monkeypatch, seen):
    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        prompt = body["messages"][-1]["content"]
        text = prompt.split("Text:\n<<<\n", 1)[-1].rsplit("\n>>>", 1)[0] if "Text:\n<<<" in prompt else ""
        if "Text to proofread" in prompt:
            src = prompt.split("Text to proofread:\n<<<\n", 1)[1].rsplit("\n>>>", 1)[0]
            content = json.dumps({"corrected": src.replace("He go ", "He goes "), "rewrites": []})
            return httpx.Response(200, json={"message": {"content": content}})
        answer = text.upper()
        if body.get("stream"):
            words = answer.split(" ")
            lines = [json.dumps({"message": {"content": w + (" " if i < len(words) - 1 else "")}, "done": False})
                     for i, w in enumerate(words)]
            lines.append(json.dumps({"message": {"content": ""}, "done": True}))
            return httpx.Response(200, content=("\n".join(lines) + "\n").encode())
        return httpx.Response(200, json={"message": {"content": answer}})

    transport = httpx.MockTransport(handler)
    original = httpx.Client.__init__
    monkeypatch.setattr(httpx.Client, "__init__", lambda self, *a, **k: original(self, *a, **{**k, "transport": transport}))


def _configure(**fields):
    app = ApplicationSettings.load()
    app = ApplicationSettings.objects.get(pk=app.pk)
    for k, v in {"ai_provider": "ollama", "ai_local_server_url": "http://127.0.0.1:9", "ai_model": "qwen3:14b", **fields}.items():
        setattr(app, k, v)
    app.save()
    cache.delete(SETTINGS_CACHE_KEY)
    cache.clear()


def test_split_for_assist_keeps_paragraphs_together():
    short = "One paragraph."
    assert split_for_assist(short) == ([short], "")
    paras = [f"Paragraph {i} " + "word " * 120 for i in range(10)]
    chunks, sep = split_for_assist("\n\n".join(paras), limit=1500)
    assert sep == "\n\n" and len(chunks) > 1
    assert all(len(c) <= 1500 for c in chunks)
    assert sep.join(chunks) == "\n\n".join(p.strip() for p in paras)


@pytest.mark.django_db
def test_long_documents_are_corrected_in_chunks_with_low_temperature(user, monkeypatch):
    seen = []
    _mock_ollama(monkeypatch, seen)
    _configure()
    text = "\n\n".join(f"paragraph {i} " + "text " * 150 for i in range(8))
    result = AIService(user).assist("correct_grammar", text)
    assert len(seen) > 1  # several requests instead of one that could be cut off
    assert result["result"].count("\n\n") == 7 and result["result"].startswith("PARAGRAPH 0 TEXT")
    assert all(b["options"]["temperature"] == 0 for b in seen)
    # Every request uses the same context size, so Ollama does not reload the model between them.
    assert len({b["options"]["num_ctx"] for b in seen}) == 1


@pytest.mark.django_db
def test_streaming_assist_reports_text_as_it_is_written(user, monkeypatch):
    seen = []
    _mock_ollama(monkeypatch, seen)
    _configure()
    pieces = []
    clock = itertools.count(0.0, 1.0)  # every piece arrives "a second" after the last, so each one is sent
    monkeypatch.setattr("apps.ai.service.time.monotonic", lambda: next(clock))
    result = AIService(user).assist("improve", "make this text better please", on_delta=pieces.append)
    assert seen[0]["stream"] is True
    assert result["result"] == "MAKE THIS TEXT BETTER PLEASE"
    assert len(pieces) >= 3 and pieces[-1] == result["result"]
    assert all(result["result"].startswith(p.strip()) for p in pieces)


@pytest.mark.django_db
def test_fast_model_is_used_for_live_checks_only(user, monkeypatch):
    seen = []
    _mock_ollama(monkeypatch, seen)
    _configure(ai_fast_model="qwen3:8b")
    service = AIService(user)
    issues, _ = service.proofread_text("He go to the office every day.")
    assert issues and seen[-1]["model"] == "qwen3:8b"
    service.assist("improve", "make this better")
    assert seen[-1]["model"] == "qwen3:14b"
    assert service.status()["fast_model"] == "qwen3:8b"


@pytest.mark.asyncio
@pytest.mark.django_db(transaction=True)
async def test_assist_socket_streams_partial_messages(user, monkeypatch):
    seen = []
    _mock_ollama(monkeypatch, seen)
    await database_sync_to_async(_configure)()
    communicator = WebsocketCommunicator(AIConsumer.as_asgi(), "/ws/ai/")
    communicator.scope["user"] = user
    connected, _ = await communicator.connect()
    assert connected
    assert (await communicator.receive_json_from())["type"] == "hello"
    await communicator.send_json_to({"id": "r1", "type": "assist", "payload": {
        "operation": "improve", "text": "one two three four five six seven eight", "stream": True}})
    messages = []
    while True:
        msg = await communicator.receive_json_from(timeout=5)
        messages.append(msg)
        if not msg.get("partial"):
            break
    final = messages[-1]
    assert final["ok"] and final["data"]["result"] == "ONE TWO THREE FOUR FIVE SIX SEVEN EIGHT"
    assert any(m.get("partial") for m in messages[:-1])
    await communicator.disconnect()
