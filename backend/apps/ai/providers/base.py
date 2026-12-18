from __future__ import annotations

import re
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
                 stop: list[str] | None = None, timeout: float | None = None, json_mode: bool = False) -> str:
        raise NotImplementedError

    def health(self) -> dict:
        raise NotImplementedError

    def list_models(self) -> list[str]:
        return []


# Reasoning models wrap a chain of thought in <think>...</think>; only the answer belongs in the document.
_THINK_BLOCK = re.compile(r"<think>.*?(</think>|$)\s*", re.DOTALL | re.IGNORECASE)


def strip_thinking(text: str) -> str:
    return _THINK_BLOCK.sub("", text or "").strip() if "<think>" in (text or "").lower() else (text or "")
