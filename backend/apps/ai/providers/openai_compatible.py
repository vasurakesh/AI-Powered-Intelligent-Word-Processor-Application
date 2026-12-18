from __future__ import annotations

import json

import httpx

from ..netguard import validate_local_endpoint
from .base import LLMProvider, ProviderError, strip_thinking


class OpenAICompatibleProvider(LLMProvider):
    """Any locally hosted server exposing the OpenAI chat-completions API
    (llama.cpp server, vLLM, LocalAI, LM Studio, text-generation-webui, TGI)."""

    name = "openai_compatible"

    def _url(self, path: str) -> str:
        base = validate_local_endpoint(self.config.base_url.rstrip("/"))
        if not base.endswith("/v1"):
            base = base + "/v1"
        return f"{base}{path}"

    def _headers(self) -> dict:
        headers = {"Content-Type": "application/json"}
        if self.config.api_key:
            headers["Authorization"] = f"Bearer {self.config.api_key}"
        return headers

    def complete(self, system, prompt, max_tokens=None, temperature=None, stop=None, timeout=None, json_mode=False) -> str:
        payload = {
            "model": self.config.model or "local-model",
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.config.max_tokens,
            "stream": False,
        }
        if stop:
            payload["stop"] = stop
        try:
            with httpx.Client(timeout=timeout or self.config.timeout, trust_env=False) as client:
                response = client.post(self._url("/chat/completions"), json=payload, headers=self._headers())
        except httpx.TimeoutException as exc:
            raise ProviderError("The local AI server did not respond in time.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Cannot reach the local AI server: {exc.__class__.__name__}") from exc
        if response.status_code >= 400:
            raise ProviderError(f"AI server returned HTTP {response.status_code}: {response.text[:200]}")
        data = response.json()
        try:
            return strip_thinking(data["choices"][0]["message"]["content"] or "")
        except (KeyError, IndexError, TypeError) as exc:
            raise ProviderError("Unexpected response format from the AI server.") from exc

    def stream(self, system, prompt, max_tokens=None, temperature=None, timeout=None):
        payload = {
            "model": self.config.model or "local-model",
            "messages": ([{"role": "system", "content": system}] if system else []) + [{"role": "user", "content": prompt}],
            "temperature": self.config.temperature if temperature is None else temperature,
            "max_tokens": max_tokens or self.config.max_tokens,
            "stream": True,
        }
        try:
            with httpx.Client(timeout=timeout or self.config.timeout, trust_env=False) as client:
                with client.stream("POST", self._url("/chat/completions"), json=payload, headers=self._headers()) as response:
                    if response.status_code >= 400:
                        response.read()
                        raise ProviderError(f"AI server returned HTTP {response.status_code}: {response.text[:200]}")
                    for line in response.iter_lines():
                        line = line.strip()
                        if not line.startswith("data:"):
                            continue
                        data = line[5:].strip()
                        if data == "[DONE]":
                            return
                        try:
                            piece = json.loads(data)["choices"][0].get("delta", {}).get("content") or ""
                        except (ValueError, KeyError, IndexError, TypeError):
                            continue
                        if piece:
                            yield piece
        except httpx.TimeoutException as exc:
            raise ProviderError("The local AI server did not respond in time.") from exc
        except httpx.HTTPError as exc:
            raise ProviderError(f"Cannot reach the local AI server: {exc.__class__.__name__}") from exc

    def list_models(self) -> list[str]:
        try:
            with httpx.Client(timeout=10, trust_env=False) as client:
                response = client.get(self._url("/models"), headers=self._headers())
            response.raise_for_status()
            return sorted(m.get("id", "") for m in response.json().get("data", []))
        except httpx.HTTPError as exc:
            raise ProviderError(f"Cannot list models: {exc.__class__.__name__}") from exc

    def health(self) -> dict:
        models = self.list_models()
        return {"ok": True, "models": models, "model_installed": not self.config.model or self.config.model in models}
