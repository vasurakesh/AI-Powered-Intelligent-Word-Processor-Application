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
    assert small._num_ctx(512) == 4096
    assert large._num_ctx(512) == 32768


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
    assert seen["options"]["num_ctx"] == 4096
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
