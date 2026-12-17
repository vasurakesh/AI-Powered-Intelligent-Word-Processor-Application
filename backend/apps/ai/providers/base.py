from __future__ import annotations

from dataclasses import dataclass


class ProviderError(Exception):
    """Raised when an AI provider is unavailable or returns an error."""


@dataclass
class LLMConfig:
    provider: str
    model: str
    base_url: str
    api_key: str = ""
    temperature: float = 0.3
    max_tokens: int = 512
    timeout: float = 60.0
    context_chars: int = 4000


class LLMProvider:
    name = "base"

    def __init__(self, config: LLMConfig):
        self.config = config

    # Synchronous API (used from DRF views / Celery)
    def complete(self, system: str, prompt: str, max_tokens: int | None = None, temperature: float | None = None,
                 stop: list[str] | None = None, timeout: float | None = None) -> str:
        raise NotImplementedError

    def health(self) -> dict:
        raise NotImplementedError

    def list_models(self) -> list[str]:
        return []
