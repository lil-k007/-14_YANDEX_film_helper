import pytest
from fastapi.testclient import TestClient

from app import memory
from app.confirmations import create_action
from main import app


@pytest.fixture(autouse=True)
def temp_file(monkeypatch, tmp_path):
    monkeypatch.setattr(memory, "DATA_FILE", tmp_path / "data" / "memory.json")


@pytest.fixture
def client():
    return TestClient(app)


def test_confirm_then_memory_crud(client):
    assert client.get("/api/memory").json() == []
    action = create_action(
        "memory_add", {"name": "Аня", "text": "любит комедии"}, "Запомнить?"
    )
    response = client.post(
        "/api/confirm", json={"action_id": action["id"], "approved": True}
    )
    assert response.status_code == 200
    assert response.json()["status"] == "done"
    records = client.get("/api/memory").json()
    assert len(records) == 1
    assert records[0]["name"] == "Аня"
    record_id = records[0]["id"]
    updated = client.put(f"/api/memory/{record_id}", json={"text": "любит драмы"})
    assert updated.status_code == 200
    assert updated.json()["text"] == "любит драмы"
    assert client.delete(f"/api/memory/{record_id}").status_code == 200
    assert client.get("/api/memory").json() == []


def test_reject_records_nothing(client):
    action = create_action("memory_add", {"name": "Боря", "text": "фантастика"}, "?")
    response = client.post(
        "/api/confirm", json={"action_id": action["id"], "approved": False}
    )
    assert response.json()["status"] == "rejected"
    assert client.get("/api/memory").json() == []


def test_confirm_action_runs_once(client):
    action = create_action("memory_add", {"name": "Аня", "text": "комедии"}, "?")
    body = {"action_id": action["id"], "approved": True}
    assert client.post("/api/confirm", json=body).json()["status"] == "done"
    assert client.post("/api/confirm", json=body).json()["status"] == "unknown"
    assert len(client.get("/api/memory").json()) == 1


def test_unknown_action(client):
    response = client.post("/api/confirm", json={"action_id": "нет", "approved": True})
    assert response.json()["status"] == "unknown"


def test_memory_not_found(client):
    assert client.put("/api/memory/нет", json={"text": "x"}).status_code == 404
    assert client.delete("/api/memory/нет").status_code == 404


def test_confirm_requires_action_id(client):
    assert client.post("/api/confirm", json={"approved": True}).status_code == 422
