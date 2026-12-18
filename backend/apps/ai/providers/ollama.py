from __future__ import annotations

import json
import os

import httpx

from ..netguard import validate_local_endpoint
from .base import LLMProvider, ProviderError, strip_thinking


# Reasoning ("thinking") models first write a long hidden chain of thought, which makes grammar fixes and
# rewrites slow enough to time out. Thinking is switched off for these families; any <think> block that
# still comes back is removed from the answer.
THINKING_FAMILIES = ("qwen3", "deepseek-r1", "magistral", "cogito")
TIMEOUT_MESSAGE = ("The local AI server did not respond in time. A larger model or a busy GPU may need a longer timeout "
                   "(Administration > AI providers).")


class OllamaProvider(LLMProvider):
    """Ollama local server (https://ollama.com) – runs GGUF models entirely offline."""

    name = "ollama"

    def _num_ctx(self, max_tokens: int = 0) -> int:
        # Ollama's default context (2-4k tokens) silently truncates long documents. Size it to the configured
        # context (about 3 characters per token) plus room for the prompt template and the longest answer.
        # The value must be the same for every request: a different num_ctx makes Ollama reload the model,
        # which costs seconds on every switch between live checks and assistant requests.
        wanted = self.config.context_chars // 3 + max(4096, self.config.max_tokens) + 512
        return int(min(32768, max(4096, 1 << (wanted - 1).bit_length())))

    def _url(self, path: str) -> str:
        base = validate_local_endpoint(self.config.base_url.rstrip("/"))
        return f"{base}{path}"

    def _payload(self, system, prompt, max_tokens, temperature, stop=None, json_mode=False, stream=False) -> dict:
        if not self.config.model:
            raise ProviderError("No model is configured for the Ollama provider.")
        payload = {
            "model": self.config.model,
            "stream": stream,
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
            "options": {
                "temperature": self.config.temperature if temperature is None else temperature,
                "num_predict": max_tokens or self.config.max_tokens,
                "num_ctx": self._num_ctx(),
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
        return payload

    def _check(self, response):
        if response.status_code == 404:
            raise ProviderError(f"Model '{self.config.model}' is not installed on the Ollama server. "
                                "Load it with scripts/ollama-import-model.sh (see README).")
        if response.status_code >= 400:
            raise ProviderError(f"Ollama returned HTTP {response.status_code}: {response.text[:200]}")

    def complete(self, system, prompt, max_tokens=None, temperature=None, stop=None, timeout=None, json_mode=False) -> str:
        payload = self._payload(system, prompt, max_tokens, temperature, stop, json_mode)
        try:
            with httpx.Client(timeout=timeout or self.config.timeout, trust_env=False) as client:
                response = client.post(self._url("/api/chat"), json=payload)
                if response.status_code == 400 and "think" in payload and "think" in response.text.lower():
                    # Older Ollama, or a variant of the family that cannot think: ask again without the flag.
                    payload.pop("think")
                    response = client.post(self._url("/api/chat"), json=payload)
        except httpx.TimeoutException as exc:
            raise ProviderError(TIMEOUT_MESSAGE) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Cannot reach the local AI server: {exc.__class__.__name__}") from exc
        self._check(response)
        data = response.json()
        return strip_thinking((data.get("message") or {}).get("content", ""))

    def stream(self, system, prompt, max_tokens=None, temperature=None, timeout=None):
        payload = self._payload(system, prompt, max_tokens, temperature, stream=True)
        # The timeout applies to the wait for each piece, not to the whole answer.
        try:
            with httpx.Client(timeout=timeout or self.config.timeout, trust_env=False) as client:
                for attempt in range(2):
                    with client.stream("POST", self._url("/api/chat"), json=payload) as response:
                        if response.status_code >= 400:
                            response.read()
                            if attempt == 0 and response.status_code == 400 and "think" in payload \
                                    and "think" in response.text.lower():
                                payload.pop("think")
                                continue
                            self._check(response)
                        for line in response.iter_lines():
                            if not line.strip():
                                continue
                            try:
                                data = json.loads(line)
                            except ValueError:
                                continue
                            if data.get("error"):
                                raise ProviderError(f"Ollama error: {str(data['error'])[:200]}")
                            piece = (data.get("message") or {}).get("content", "")
                            if piece:
                                yield piece
                            if data.get("done"):
                                return
                    return
        except httpx.TimeoutException as exc:
            raise ProviderError(TIMEOUT_MESSAGE) from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Cannot reach the local AI server: {exc.__class__.__name__}") from exc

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
