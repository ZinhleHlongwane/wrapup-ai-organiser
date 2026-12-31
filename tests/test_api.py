from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.main import app

SAMPLE = (Path(__file__).resolve().parent.parent / "samples" / "1_weekly_standup.txt").read_text(encoding="utf-8")


@pytest.fixture
def client():
    with TestClient(app) as c:
        yield c


def test_health_reports_no_ai_without_key(client):
    assert client.get("/api/health").json()["ai_enabled"] is False


def test_index_page_served(client):
    r = client.get("/")
    assert r.status_code == 200 and "Wrapup" in r.text


def test_samples_endpoint(client):
    names = [s["name"] for s in client.get("/api/samples").json()]
    assert len(names) >= 3


def test_create_note_extracts_and_stores(client):
    r = client.post("/api/notes", json={"text": SAMPLE})
    assert r.status_code == 201
    note = r.json()
    assert note["title"] == "Weekly product stand-up"
    assert note["note_date"] == "2027-01-11"                 # taken from the Date: line
    assert note["source"] == "rules" and note["ai_error"]
    owners = {a["owner"] for a in note["actions"]}
    assert {"Sipho", "Thandi", "Lerato", "Kabelo"} <= owners
    assert len(client.get("/api/actions").json()) == len(note["actions"])


def test_explicit_note_date_wins(client):
    note = client.post("/api/notes", json={"text": "Sam will call the bank by Friday.", "note_date": "2027-03-01"}).json()
    assert note["actions"][0]["due"] == "2027-03-05"


def test_update_mark_done_and_filter(client):
    note = client.post("/api/notes", json={"text": SAMPLE}).json()
    first = note["actions"][0]["id"]
    done = client.patch(f"/api/actions/{first}", json={"status": "done"}).json()
    assert done["status"] == "done" and done["done_at"]
    assert all(a["status"] == "todo" for a in client.get("/api/actions", params={"status": "todo"}).json())
    assert [a["id"] for a in client.get("/api/actions", params={"status": "done"}).json()] == [first]
    reopened = client.patch(f"/api/actions/{first}", json={"status": "todo"}).json()
    assert reopened["done_at"] is None


def test_fix_missing_owner_and_date_by_hand(client):
    note = client.post("/api/notes", json={"text": SAMPLE}).json()
    venue = next(a for a in note["actions"] if "venue" in a["task"].lower())
    assert venue["due"] is None
    fixed = client.patch(f"/api/actions/{venue['id']}", json={"owner": "Zodwa", "due": "2027-02-01"}).json()
    assert (fixed["owner"], fixed["due"]) == ("Zodwa", "2027-02-01")
    cleared = client.patch(f"/api/actions/{venue['id']}", json={"owner": None}).json()
    assert cleared["owner"] is None
    assert client.get("/api/actions", params={"owner": "__none__"}).json()


def test_owner_filter_is_case_insensitive(client):
    client.post("/api/notes", json={"text": SAMPLE})
    assert client.get("/api/actions", params={"owner": "sipho"}).json()


def test_validation_and_404s(client):
    assert client.post("/api/notes", json={"text": ""}).status_code == 422
    assert client.post("/api/notes", json={"text": "x" * 20001}).status_code == 422
    assert client.patch("/api/actions/9999", json={"status": "done"}).status_code == 404
    assert client.patch("/api/actions/1", json={"priority": "urgent"}).status_code == 422
    assert client.get("/api/notes/9999").status_code == 404
    assert client.delete("/api/actions/9999").status_code == 404


def test_delete_note_removes_its_actions(client):
    note = client.post("/api/notes", json={"text": SAMPLE}).json()
    assert client.delete(f"/api/notes/{note['id']}").status_code == 204
    assert client.get("/api/actions").json() == []


def test_empty_note_stores_with_no_actions(client):
    note = client.post("/api/notes", json={"text": "Lovely weather today and nothing else happened."}).json()
    assert note["actions"] == []
