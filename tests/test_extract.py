import json
from datetime import date

import httpx

from app.config import LLMSettings
from app.extract import extract

NOTE = "Thandi will send the budget by Friday. Sipho should fix the login bug."
REF = date(2027, 1, 11)
KEYED = LLMSettings(api_key="sk-test-secret", base_url="https://llm.example/v1", model="test-model")


def client_returning(content, status=200, seen=None):
    def handler(request: httpx.Request) -> httpx.Response:
        if seen is not None:
            seen.append(request)
        if status != 200:
            return httpx.Response(status, json={"error": "nope"})
        return httpx.Response(200, json={"choices": [{"message": {"content": content}}]})

    return httpx.Client(transport=httpx.MockTransport(handler))


GOOD = json.dumps({
    "summary": "Budget and login bug.",
    "actions": [
        {"task": "Send the budget", "owner": "Thandi", "due_text": "by Friday", "priority": "medium",
         "evidence": "Thandi will send the budget by Friday."},
        {"task": "Fix the login bug", "owner": "Sipho", "due_text": None, "priority": "high",
         "evidence": "Sipho should fix the login bug."},
    ],
})


def test_no_key_uses_rules():
    r = extract(NOTE, REF, settings=LLMSettings("", "https://x", "m"))
    assert r.source == "rules" and "No LLM_API_KEY" in r.ai_error
    assert {a.owner for a in r.actions} == {"Thandi", "Sipho"}


def test_ai_path_is_used_and_validated():
    seen = []
    r = extract(NOTE, REF, settings=KEYED, client=client_returning(GOOD, seen=seen))
    assert r.source == "ai" and r.ai_error is None
    assert r.actions[0].due == date(2027, 1, 15)
    req = seen[0]
    assert req.url == "https://llm.example/v1/chat/completions"
    body = json.loads(req.content)
    assert body["model"] == "test-model" and body["temperature"] == 0
    assert "2027-01-11" in body["messages"][1]["content"] and "Monday" in body["messages"][1]["content"]


def test_code_fenced_json_is_accepted():
    r = extract(NOTE, REF, settings=KEYED, client=client_returning("```json\n" + GOOD + "\n```"))
    assert r.source == "ai" and len(r.actions) == 2


def test_garbage_falls_back_to_rules():
    r = extract(NOTE, REF, settings=KEYED, client=client_returning("Sure! Here are your tasks: ..."))
    assert r.source == "rules" and "AI step failed" in r.ai_error
    assert len(r.actions) == 2


def test_http_error_falls_back_and_never_leaks_the_key():
    r = extract(NOTE, REF, settings=KEYED, client=client_returning("", status=401))
    assert r.source == "rules" and "401" in r.ai_error
    assert "sk-test-secret" not in r.ai_error


def test_hallucinated_actions_trigger_fallback():
    bad = json.dumps({"summary": "x", "actions": [
        {"task": "Book a flight", "owner": None, "due_text": None, "priority": "low", "evidence": "Book a flight to Paris."}]})
    r = extract(NOTE, REF, settings=KEYED, client=client_returning(bad))
    assert r.source == "rules" and "failed the checks" in r.ai_error


def test_partly_hallucinated_keeps_the_real_items():
    mixed = json.loads(GOOD)
    mixed["actions"].append({"task": "Book a flight", "owner": None, "due_text": None, "priority": "low", "evidence": "Book a flight to Paris."})
    r = extract(NOTE, REF, settings=KEYED, client=client_returning(json.dumps(mixed)))
    assert r.source == "ai" and len(r.actions) == 2 and r.warnings
