"""Self-hosted LibreTranslate server (Argos Translate models, works offline)."""
from __future__ import annotations

import httpx

from ..netguard import validate_local_endpoint
from .base import ProviderError

LANGUAGE_CODES = {
    "english": "en", "hindi": "hi", "french": "fr", "german": "de", "spanish": "es", "portuguese": "pt",
    "italian": "it", "dutch": "nl", "arabic": "ar", "chinese": "zh", "japanese": "ja", "korean": "ko",
    "russian": "ru", "tamil": "ta", "telugu": "te", "bengali": "bn", "marathi": "mr", "urdu": "ur", "turkish": "tr",
}


def translate_with_libretranslate(base_url: str, text: str, target_language: str, timeout: float = 60) -> str:
    code = LANGUAGE_CODES.get(target_language.strip().lower(), target_language.strip().lower()[:5])
    url = validate_local_endpoint(base_url.rstrip("/")) + "/translate"
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.post(url, json={"q": text, "source": "auto", "target": code, "format": "text"})
    except httpx.HTTPError as exc:
        raise ProviderError(f"Translation server unavailable: {exc.__class__.__name__}") from exc
    if response.status_code >= 400:
        raise ProviderError(f"Translation failed: {response.text[:200]}")
    return response.json().get("translatedText", "")
