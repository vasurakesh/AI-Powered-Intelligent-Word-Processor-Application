import json

import httpx
import pytest
from django.core.management import call_command
from django.core.management.base import CommandError

from apps.ai.netguard import validate_local_endpoint
from apps.ai.providers.base import LLMConfig, ProviderError
from apps.ai.providers.ollama import OllamaProvider
from apps.common.models import ApplicationSettings

pytestmark = pytest.mark.django_db


def test_host_ollama_address_is_allowed_offline():
    # A systemd Ollama on the Docker host is reached through host.docker.internal.
    assert validate_local_endpoint("http://host.docker.internal:11434", resolve=False)


def test_context_window_follows_admin_setting():
    small = OllamaProvider(LLMConfig("ollama", "m", "http://ollama:11434", context_chars=4000))
    large = OllamaProvider(LLMConfig("ollama", "m", "http://ollama:11434", context_chars=60000))
    assert small._num_ctx(512) == 8192
    assert large._num_ctx(512) == 32768
    # The same for every request size, so Ollama never reloads the model between live checks and the assistant.
    assert small._num_ctx(4000) == small._num_ctx(50) == small._num_ctx()


def test_chat_request_sends_num_ctx_and_keep_alive(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "Improved text."}})

    transport = httpx.MockTransport(handler)
    real_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real_client(transport=transport, **{x: y for x, y in k.items() if x != "trust_env"}))
    monkeypatch.setenv("OLLAMA_KEEP_ALIVE", "1h")
    provider = OllamaProvider(LLMConfig("ollama", "llama3.2:3b", "http://host.docker.internal:11434", context_chars=8000))
    assert provider.complete("system", "Improve this") == "Improved text."
    assert seen["model"] == "llama3.2:3b"
    assert seen["options"]["num_ctx"] == 8192
    assert seen["keep_alive"] == "1h"


def test_missing_model_explains_how_to_load_it(monkeypatch):
    transport = httpx.MockTransport(lambda r: httpx.Response(404, json={"error": "model not found"}))
    real_client = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real_client(transport=transport, **{x: y for x, y in k.items() if x != "trust_env"}))
    provider = OllamaProvider(LLMConfig("ollama", "missing", "http://ollama:11434"))
    with pytest.raises(ProviderError, match="ollama-import-model"):
        provider.complete("", "hi")


def test_configure_ai_command_sets_provider_model_and_url():
    call_command("configure_ai", provider="ollama", model="llama3.2:3b", url="http://host.docker.internal:11434", timeout=120)
    app = ApplicationSettings.objects.get()
    assert (app.ai_provider, app.ai_model, app.ai_local_server_url, app.ai_timeout_seconds) == (
        "ollama", "llama3.2:3b", "http://host.docker.internal:11434", 120)
    # The cached copy used by requests is refreshed immediately.
    assert ApplicationSettings.load().ai_model == "llama3.2:3b"


def test_configure_ai_rejects_internet_endpoints():
    with pytest.raises(CommandError, match="offline"):
        call_command("configure_ai", provider="ollama", url="http://8.8.8.8:11434")


def test_configure_ai_openai_compatible_uses_endpoint_field():
    call_command("configure_ai", provider="openai_compatible", url="http://host.docker.internal:8001/v1/", model="local")
    app = ApplicationSettings.objects.get()
    assert app.ai_api_endpoint == "http://host.docker.internal:8001/v1"


def _mock(monkeypatch, handler):
    real_client = httpx.Client
    transport = httpx.MockTransport(handler)
    monkeypatch.setattr(httpx, "Client", lambda *a, **k: real_client(transport=transport, **{x: y for x, y in k.items() if x != "trust_env"}))


def test_thinking_model_is_asked_not_to_think_and_think_block_is_removed(monkeypatch):
    seen = []

    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"message": {"content": "<think>\nLet me check the grammar...\n</think>\n\nThe cats are here."}})

    _mock(monkeypatch, handler)
    provider = OllamaProvider(LLMConfig("ollama", "qwen3:14b", "http://host.docker.internal:11434"))
    assert provider.complete("", "Fix: The cats is here.") == "The cats are here."
    assert seen[0]["think"] is False


def test_other_models_get_no_think_flag(monkeypatch):
    seen = []
    _mock(monkeypatch, lambda r: (seen.append(json.loads(r.content)), httpx.Response(200, json={"message": {"content": "ok"}}))[1])
    OllamaProvider(LLMConfig("ollama", "llama3.1:8b", "http://ollama:11434")).complete("", "hi")
    assert "think" not in seen[0]


def test_think_flag_is_dropped_when_ollama_rejects_it(monkeypatch):
    seen = []

    def handler(request):
        body = json.loads(request.content)
        seen.append(body)
        if "think" in body:
            return httpx.Response(400, json={"error": '"qwen3-instruct" does not support thinking'})
        return httpx.Response(200, json={"message": {"content": "Answer."}})

    _mock(monkeypatch, handler)
    assert OllamaProvider(LLMConfig("ollama", "qwen3-instruct", "http://ollama:11434")).complete("", "hi") == "Answer."
    assert len(seen) == 2 and "think" not in seen[1]


def test_unclosed_think_block_is_removed():
    from apps.ai.providers.base import strip_thinking
    assert strip_thinking("<think>still thinking when the token limit hit") == ""
    assert strip_thinking("No thinking here.") == "No thinking here."


def test_channel_layer_tolerates_idle_websockets(monkeypatch):
    # redis-py's 5 s default socket timeout equals channels-redis's blocking receive and dropped every idle
    # WebSocket after 5 s ("connection lost" on grammar / improve writing). Production config must raise it.
    import importlib

    from config import settings as prod_settings

    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("DJANGO_SECRET_KEY", "test")
    try:
        host = importlib.reload(prod_settings).CHANNEL_LAYERS["default"]["CONFIG"]["hosts"][0]
        assert host["socket_timeout"] > 5
    finally:
        monkeypatch.undo()
        importlib.reload(prod_settings)
