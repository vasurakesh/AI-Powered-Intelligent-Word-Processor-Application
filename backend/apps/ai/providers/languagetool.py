"""Self-hosted LanguageTool server (runs offline in its own container)."""
from __future__ import annotations

import httpx

from ..engines.issues import Issue
from ..netguard import validate_local_endpoint
from .base import ProviderError


def check_with_languagetool(base_url: str, text: str, language: str = "en-US", timeout: float = 8.0) -> list[Issue]:
    url = validate_local_endpoint(base_url.rstrip("/")) + "/v2/check"
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            response = client.post(url, data={"text": text, "language": language})
        response.raise_for_status()
    except httpx.HTTPError as exc:
        raise ProviderError(f"LanguageTool unavailable: {exc.__class__.__name__}") from exc
    issues = []
    for match in response.json().get("matches", []):
        category = (match.get("rule", {}).get("category", {}).get("id") or "").upper()
        issue_type = (match.get("rule", {}).get("issueType") or "").lower()
        if category in {"TYPOS"} or issue_type == "misspelling":
            kind = "spelling"
        elif category in {"STYLE", "REDUNDANCY", "PLAIN_ENGLISH", "TYPOGRAPHY", "CASING"} or issue_type in {"style", "locale-violation"}:
            kind = "style"
        else:
            kind = "grammar"
        offset, length = match.get("offset", 0), match.get("length", 0)
        issues.append(Issue(
            start=offset, end=offset + length, type=kind, rule=f"LT_{match.get('rule', {}).get('id', 'RULE')}",
            message=match.get("shortMessage") or match.get("message", "Possible issue"),
            explanation=match.get("message", ""),
            replacements=[r.get("value", "") for r in match.get("replacements", [])[:5]],
            source="languagetool",
        ))
    return issues


def languagetool_health(base_url: str) -> dict:
    url = validate_local_endpoint(base_url.rstrip("/")) + "/v2/languages"
    try:
        with httpx.Client(timeout=5, trust_env=False) as client:
            response = client.get(url)
        response.raise_for_status()
        return {"ok": True, "languages": len(response.json())}
    except httpx.HTTPError as exc:
        raise ProviderError(f"LanguageTool unavailable: {exc.__class__.__name__}") from exc
