from __future__ import annotations

import os

import httpx

from ..netguard import validate_local_endpoint
from .base import LLMProvider, ProviderError, strip_thinking


# Reasoning ("thinking") models first write a long hidden chain of thought, which makes grammar fixes and
# rewrites slow enough to time out. Thinking is switched off for these families; any <think> block that
# still comes back is removed from the answer.
THINKING_FAMILIES = ("qwen3", "deepseek-r1", "magistral", "cogito")


class OllamaProvider(LLMProvider):
    """Ollama local server (https://ollama.com) – runs GGUF models entirely offline."""

    name = "ollama"

    def _num_ctx(self, max_tokens: int) -> int:
        # Ollama's default context (2-4k tokens) silently truncates long documents. Size it to the configured
        # context (about 3 characters per token) plus room for the prompt template and the answer.
        wanted = self.config.context_chars // 3 + max_tokens + 512
        return int(min(32768, max(2048, 1 << (wanted - 1).bit_length())))

    def _url(self, path: str) -> str:
        base = validate_local_endpoint(self.config.base_url.rstrip("/"))
        return f"{base}{path}"

    def complete(self, system, prompt, max_tokens=None, temperature=None, stop=None, timeout=None, json_mode=False) -> str:
        if not self.config.model:
            raise ProviderError("No model is configured for the Ollama provider.")
        payload = {
            "model": self.config.model,
            "stream": False,
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
            "options": {
                "temperature": self.config.temperature if temperature is None else temperature,
                "num_predict": max_tokens or self.config.max_tokens,
                "num_ctx": self._num_ctx(max_tokens or self.config.max_tokens),
            },
            # Keep the model loaded between requests so suggestions do not wait for a reload.
            "keep_alive": os.environ.get("OLLAMA_KEEP_ALIVE", "30m"),
        }
        if stop:
            payload["options"]["stop"] = stop
        if json_mode:
            payload["format"] = "json"
        if self.config.model.lower().split("/")[-1].startswith(THINKING_FAMILIES):
            payload["think"] = False
        try:
            with httpx.Client(timeout=timeout or self.config.timeout, trust_env=False) as client:
                response = client.post(self._url("/api/chat"), json=payload)
                if response.status_code == 400 and "think" in payload and "think" in response.text.lower():
                    # Older Ollama, or a variant of the family that cannot think: ask again without the flag.
                    payload.pop("think")
                    response = client.post(self._url("/api/chat"), json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError("The local AI server did not respond in time. A larger model or a busy GPU may "
                                "need a longer timeout (Administration > AI providers).") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Cannot reach the local AI server: {exc.__class__.__name__}") from exc
        if response.status_code == 404:
            raise ProviderError(f"Model '{self.config.model}' is not installed on the Ollama server. "
                                "Load it with scripts/ollama-import-model.sh (see README).")
        if response.status_code >= 400:
            raise ProviderError(f"Ollama returned HTTP {response.status_code}: {response.text[:200]}")
        data = response.json()
        return strip_thinking((data.get("message") or {}).get("content", ""))

    def list_models(self) -> list[str]:
        try:
            with httpx.Client(timeout=10, trust_env=False) as client:
                response = client.get(self._url("/api/tags"))
            response.raise_for_status()
            return sorted(m.get("name", "") for m in response.json().get("models", []))
        except httpx.HTTPError as exc:
            raise ProviderError(f"Cannot list models: {exc.__class__.__name__}") from exc

    def health(self) -> dict:
        models = self.list_models()
        return {"ok": True, "models": models, "model_installed": self.config.model in models or
                any(m.split(":")[0] == self.config.model for m in models)}
