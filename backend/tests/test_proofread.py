"""Grammarly-style live proofreading with a (mocked) local language model."""
import json

import httpx
import pytest
from django.core.cache import cache

from apps.ai.engines.proofread import diff_issues, parse_response
from apps.ai.engines.spelling import is_known
from apps.ai.service import AIService

pytestmark = pytest.mark.django_db


def _cards(original, corrected):
    return [(original[i.start:i.end], i.replacements[0], i.type, i.title) for i in diff_issues(original, corrected, is_known)]


def test_diff_turns_corrections_into_cards():
    cards = _cards("CDR and Sandbox implementation in SFT web Application.",
                   "CDR and Sandbox implementation in the SFT web application.")
    assert ("SFT", "the SFT", "grammar", "Add an article") in cards
    assert ("Application", "application", "grammar", "Fix capitalization") in cards

    cards = _cards("I recieve a email yesterday from my manger.", "I received an email yesterday from my manager.")
    assert ("recieve", "received", "spelling", "Correct the spelling") in cards
    assert ("a", "an", "grammar", "Correct the article") in cards
    assert ("manger", "manager", "spelling", "Correct the spelling") in cards

    cards = _cards("He go to school and its fine", "He goes to school, and it's fine.")
    assert ("go", "goes", "grammar", "Change the verb form") in cards
    assert ("school", "school,", "grammar", "Add a comma") in cards
    assert ("its", "it's", "grammar", "Fix the apostrophe") in cards
    assert ("fine", "fine.", "grammar", "Add a period") in cards

    assert _cards("I go there everyday.", "I go there every day.") == [("everyday", "every day", "grammar", "Split into two words")]

    cards = _cards("We discussed about the budget.", "We discussed the budget.")
    assert cards == [("discussed about", "discussed", "grammar", "Remove the unnecessary word")]


def test_diff_ignores_identical_and_whitespace_only_changes():
    assert _cards("All good here.", "All good here.") == []
    assert _cards("All  good here.", "All good here.") == []


def test_parse_response_rejects_rewritten_paragraphs():
    original = "The report are ready."
    corrected, rewrites = parse_response(json.dumps({"corrected": "The report is ready.", "rewrites": []}), original)
    assert corrected == "The report is ready."
    corrected, _ = parse_response(json.dumps({"corrected": "Something completely different was written by the model."}),
                                  original)
    assert corrected == ""
    assert parse_response("not json", original) == ("", [])


@pytest.fixture
def mock_llm(admin_client, monkeypatch):
    admin_client.patch("/api/ai/settings/", {"ai_provider": "ollama", "ai_local_server_url": "http://127.0.0.1:9",
                                             "ai_model": "qwen3:14b"}, format="json")
    calls = []

    def handler(request):
        body = json.loads(request.content)
        prompt = body["messages"][-1]["content"]
        calls.append(body)
        text = prompt.split("Text to proofread:\n<<<\n", 1)[1].rsplit("\n>>>", 1)[0]
        corrected = (text.replace("He go ", "He goes ").replace("a email", "an email").replace("recieve", "received")
                     .replace(" in SFT", " in the SFT"))
        rewrites = []
        if "In order to" in text:
            rewrites = [{"sentence": "In order to finish the work we need to make a decision about it.",
                         "rewrite": "To finish the work, we need to decide.", "reason": "Shorter and clearer."}]
        content = json.dumps({"corrected": corrected, "rewrites": rewrites})
        return httpx.Response(200, json={"message": {"content": content}})

    transport = httpx.MockTransport(handler)
    original = httpx.Client.__init__

    def patched(self, *args, **kwargs):
        kwargs["transport"] = transport
        original(self, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "__init__", patched)
    cache.clear()
    return calls


def test_live_proofread_uses_local_llm_and_caches_sentences(user, mock_llm, client):
    client.force_login(user)
    assert client.get("/api/ai/config/").json()["live_proofread"] is True
    service = AIService(user)
    text = "He go to work. I recieve a email today."
    issues, error = service.proofread_text(text)
    assert error == ""
    fixes = {i["original"]: (i["replacements"][0], i["title"]) for i in issues}
    assert fixes["go"] == ("goes", "Change the verb form")
    assert fixes["recieve"] == ("received", "Correct the spelling")
    assert fixes["a"] == ("an", "Correct the article")
    assert all(i["source"] == "llm" and i["sentence"] for i in issues)
    assert len(mock_llm) == 1 and mock_llm[0]["format"] == "json" and mock_llm[0]["think"] is False

    # Adding a sentence only sends the new sentence to the model.
    issues, _ = service.proofread_text(text + " Deploy it in SFT web application.")
    assert len(mock_llm) == 2
    assert "He go" not in mock_llm[1]["messages"][-1]["content"].split("Text to proofread:")[1]
    assert {i["original"] for i in issues} >= {"go", "recieve", "SFT"}


def test_rewrite_suggestions_and_rest_endpoint(user, mock_llm, client):
    client.force_login(user)
    text = "In order to finish the work we need to make a decision about it."
    r = client.post("/api/ai/proofread/", {"blocks": [{"id": "1", "text": text}]}, content_type="application/json")
    assert r.status_code == 200
    issues = r.json()["results"][0]["issues"]
    rewrite = [i for i in issues if i["rule"] == "LLM_REWRITE"]
    assert rewrite and rewrite[0]["replacements"] == ["To finish the work, we need to decide."]
    assert rewrite[0]["title"] == "Improve your text" and rewrite[0]["type"] == "style"


def test_proofread_disabled_without_llm(user):
    service = AIService(user)
    assert service.live_proofread is False
    assert service.proofread_text("He go to the office every day.") == ([], "")


def test_proofread_reports_server_errors(user, admin_client, monkeypatch):
    admin_client.patch("/api/ai/settings/", {"ai_provider": "ollama", "ai_local_server_url": "http://127.0.0.1:9",
                                             "ai_model": "qwen3:14b"}, format="json")
    transport = httpx.MockTransport(lambda request: httpx.Response(500, text="boom"))
    original = httpx.Client.__init__
    monkeypatch.setattr(httpx.Client, "__init__", lambda self, *a, **k: original(self, *a, **{**k, "transport": transport}))
    cache.clear()
    issues, error = AIService(user).proofread_text("He go to the office every day.")
    assert issues == [] and "500" in error
