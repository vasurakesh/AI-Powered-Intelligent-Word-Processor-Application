"""AI engine quality tests (offline built-in engines)."""
import time

import pytest

from apps.ai.service import AIService

pytestmark = pytest.mark.django_db


@pytest.fixture
def service(user):
    return AIService(user)


def _replacements(issues):
    return {i["original"]: i["replacements"][0] for i in issues if i["replacements"]}


def test_contextual_spelling(service):
    issues = service.analyze_text("I am going to the ofice tommorow.")
    fixes = _replacements(issues)
    assert fixes["ofice"] == "office"
    assert fixes["tommorow"] == "tomorrow"
    assert all(i["type"] == "spelling" for i in issues)
    assert issues[0]["corrected_sentence"].startswith("I am going to the office")


@pytest.mark.parametrize("text,original,fix", [
    ("He go to school every day.", "go", "goes"),
    ("They is happy with the result.", "is", "are"),
    ("I has a meeting today.", "has", "have"),
    ("She ate a apple.", "a", "an"),
    ("This is an useful tool.", "an", "a"),
    ("We discussed about the budget.", "discussed about", "discussed"),
    ("It depends of the weather.", "depends of", "depends on"),
    ("I go to the office yesterday.", "go", "went"),
    ("She could of finished earlier.", "could of", "could have"),
    ("This is better then before.", "better then", "better than"),
    ("The the report is ready.", "The the", "The"),
    ("We should went home.", "went", "go"),
    ("There is many reasons.", "is", "are"),
    ("The meeting is in Monday.", "in", "on"),
])
def test_grammar_rules(service, text, original, fix):
    fixes = _replacements(service.analyze_text(text))
    assert fixes.get(original, fixes.get(original.strip())) == fix, fixes


def test_issue_types_and_explanations(service):
    issues = service.analyze_text("In order to succeed, we must return back to basics and he go there.")
    types = {i["type"] for i in issues}
    assert {"style", "grammar"} <= types
    for issue in issues:
        assert issue["message"] and issue["explanation"]
        assert issue["sentence"]


def test_no_false_alarms_on_correct_text(service):
    text = ("Please find attached the quarterly report for your review. The meeting will be conducted on Monday. "
            "All departments are requested to submit their respective reports before the stipulated deadline.")
    issues = [i for i in service.analyze_text(text) if i["type"] != "style"]
    assert issues == []


def test_personal_dictionary(user):
    user.preferences.personal_dictionary = ["Zyntrax"]
    user.preferences.save()
    issues = AIService(user).analyze_text("The Zyntrax platform is ready.")
    assert not [i for i in issues if i["original"] == "Zyntrax"]


@pytest.mark.parametrize("before,expected", [
    ("Please find ", {"attached", "below", "enclosed"}),
    ("The meeting will be conducted on ", {"Monday", "Tuesday"}),
])
def test_next_word_prediction(service, before, expected):
    words = {w["word"] for w in service.predict(before)["next_words"]}
    assert expected <= words


def test_sentence_prediction(service):
    r = service.predict("We are planning to implement an AI-based")
    assert r["completion"].strip().startswith("document management system")
    r = service.predict("All departments are requested to submit ")
    assert r["completion"] == "their respective reports before the stipulated deadline."
    assert r["source"] == "ngram"


def test_word_completion(service):
    r = service.predict("Thank you for your sup")
    assert r["partial"] == "sup"
    assert r["next_words"][0]["word"] == "support"
    assert r["next_words"][0]["insert"] == "port"


def test_context_aware_prediction(service):
    context = "The Falcon Analytics Platform processes invoices. The Falcon Analytics Platform reduces errors. " * 3
    r = service.predict("Our team deployed the Falcon ", context=context)
    assert r["next_words"][0]["word"].lower() == "analytics"


def test_prediction_cancelled_mid_word_after(service):
    assert service.predict("Hello", after="world")["completion"] == ""


def test_assistant_builtin_operations(service):
    r = service.assist("correct_grammar", "He go to the ofice yesterday.")
    assert "goes" in r["result"] or "went" in r["result"]
    assert "office" in r["result"]
    r = service.assist("professional", "We gonna fix the stuff asap, don't worry.")
    assert "gonna" not in r["result"] and "asap" not in r["result"].lower()
    r = service.assist("simplify", "We will utilize the system to facilitate approximately ten requests.")
    assert "use" in r["result"] and "help" in r["result"] and "about" in r["result"]
    long_text = ("Artificial intelligence is transforming offices. " * 1 +
                 "Documents are created faster with predictive text. Grammar errors are caught early. "
                 "Teams collaborate on shared drafts. The weather was pleasant. Costs fell as automation increased. "
                 "Managers review reports more quickly than before.")
    r = service.assist("summarize", long_text)
    assert 0 < len(r["result"]) < len(long_text)


def test_assistant_requires_llm_for_generation(service):
    from apps.ai.service import AIError

    with pytest.raises(AIError) as exc:
        service.assist("translate", "Hello", {"language": "French"})
    assert exc.value.code == "requires_llm"


def test_response_time_and_large_document(service):
    paragraph = ("The project team reviewed the quarterly results and agreed on the next steps for the rollout. "
                 "Several departments requested additional training before the deadline. ")
    blocks = [{"id": str(i), "text": paragraph + f"Item {i} was discused in detail.", "kind": "paragraph"} for i in range(200)]
    start = time.perf_counter()
    results = service.analyze_blocks(blocks)
    elapsed = time.perf_counter() - start
    assert len(results) == 200
    assert all(any(i["original"] == "discused" for i in r["issues"]) for r in results)
    assert elapsed < 20
    start = time.perf_counter()
    service.analyze_blocks(blocks)  # cached
    assert time.perf_counter() - start < 2
    start = time.perf_counter()
    for _ in range(50):
        service.predict("Please find attached the ")
    assert (time.perf_counter() - start) / 50 < 0.2


def test_ai_api_endpoints(client):
    r = client.post("/api/ai/analyze/", {"blocks": [{"id": "b1", "text": "She go home."}]}, format="json")
    assert r.status_code == 200
    assert r.json()["results"][0]["issues"][0]["replacements"] == ["goes"]
    r = client.post("/api/ai/predict/", {"before": "Please find "}, format="json")
    assert r.status_code == 200 and r.json()["next_words"]
    r = client.post("/api/ai/assist/", {"operation": "improve", "text": "We will return back soon."}, format="json")
    assert r.status_code == 200 and "return back" not in r.json()["result"]
    r = client.post("/api/ai/assist/", {"operation": "explain", "text": "Hello"}, format="json")
    assert r.status_code == 503 and r.json()["code"] == "requires_llm"
    assert client.get("/api/ai/config/").status_code == 200


def test_admin_settings_and_offline_guard(client, admin_client):
    assert client.get("/api/ai/settings/").status_code == 403
    r = admin_client.patch("/api/ai/settings/", {"ai_provider": "ollama", "ai_local_server_url": "https://api.example.com"},
                           format="json")
    assert r.status_code == 400  # public internet endpoint rejected
    r = admin_client.patch("/api/ai/settings/", {"ai_provider": "ollama", "ai_local_server_url": "http://ollama:11434",
                                                 "ai_model": "llama3.2", "ai_api_key": "secret-key"}, format="json")
    assert r.status_code == 200, r.json()
    assert "ai_api_key" not in r.json() and r.json()["has_api_key"] is True
    assert "secret-key" not in str(r.content)
    public = client.get("/api/ai/config/").json()
    assert "api_key" not in str(public)
    assert public["llm_configured"] is True


def test_llm_provider_with_mock(user, monkeypatch, admin_client):
    """LLM path is exercised against a mocked local server (no network)."""
    import httpx

    admin_client.patch("/api/ai/settings/", {"ai_provider": "openai_compatible", "ai_api_endpoint": "http://127.0.0.1:9/v1",
                                             "ai_model": "local"}, format="json")

    def handler(request):
        import json

        body = json.loads(request.content)
        prompt = body["messages"][-1]["content"]
        reply = "Bonjour" if "French" in prompt else "their respective reports on time."
        return httpx.Response(200, json={"choices": [{"message": {"content": reply}}]})

    transport = httpx.MockTransport(handler)
    original = httpx.Client.__init__

    def patched(self, *args, **kwargs):
        kwargs["transport"] = transport
        original(self, *args, **kwargs)

    monkeypatch.setattr(httpx.Client, "__init__", patched)
    from django.core.cache import cache

    cache.clear()
    service = AIService(user)
    assert service.assist("translate", "Hello", {"language": "French"})["result"] == "Bonjour"
    r = service.predict("All departments are requested to submit ")
    assert r["source"] == "llm" and r["completion"].startswith("their respective")
