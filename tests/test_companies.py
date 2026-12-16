import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app import companies, confirmations, main, picker, voting


@pytest.fixture
def company_file(tmp_path, monkeypatch):
    path = tmp_path / "companies.json"
    monkeypatch.setattr(companies, "COMPANIES_PATH", path)
    return path


def test_missing_file_is_an_empty_company_list(company_file):
    assert companies.list_companies() == []
    assert not company_file.exists()


def test_company_and_participant_updates_are_persisted(company_file):
    company = companies.create_company("  Вечернее кино  ")
    assert company["name"] == "Вечернее кино"
    assert len(company["company_id"]) == 32

    renamed = companies.update_company(company["company_id"], "Наши друзья")
    participant = companies.add_participant(
        company["company_id"], "Аня", "Лёгкая комедия"
    )
    updated = companies.update_participant(
        company["company_id"], participant["participant_id"], "Аня", "Драма"
    )

    assert renamed["name"] == "Наши друзья"
    assert updated["wishes"] == "Драма"
    saved = json.loads(company_file.read_text(encoding="utf-8"))
    assert saved[0]["participants"][0]["wishes"] == "Драма"


def test_same_participant_name_in_different_companies_stays_independent(company_file):
    first = companies.create_company("Первая компания")
    second = companies.create_company("Вторая компания")
    first_person = companies.add_participant(
        first["company_id"], "Аня", "Комедия"
    )
    second_person = companies.add_participant(
        second["company_id"], "Аня", "Фантастика"
    )

    assert first_person["participant_id"] != second_person["participant_id"]
    saved = companies.list_companies()
    assert saved[0]["participants"][0]["wishes"] == "Комедия"
    assert saved[1]["participants"][0]["wishes"] == "Фантастика"


def test_duplicate_participant_name_inside_one_company_is_rejected(company_file):
    company = companies.create_company("Одна компания")
    companies.add_participant(company["company_id"], "Аня", "Комедия")

    with pytest.raises(ValueError, match="уже есть"):
        companies.add_participant(company["company_id"], " аНя ", "Драма")


def test_delete_participant_removes_its_profile_only_from_selected_company(company_file):
    first = companies.create_company("Первая компания")
    second = companies.create_company("Вторая компания")
    first_person = companies.add_participant(first["company_id"], "Аня", "Комедия")
    second_person = companies.add_participant(second["company_id"], "Аня", "Фантастика")
    companies.add_participant(first["company_id"], "Борис", "Детективы")

    deleted = companies.delete_participant(
        first["company_id"], first_person["participant_id"]
    )

    assert deleted == first_person
    saved = companies.list_companies()
    assert [person["name"] for person in saved[0]["participants"]] == ["Борис"]
    assert saved[1]["participants"] == [second_person]


def test_delete_unknown_participant_raises_key_error(company_file):
    company = companies.create_company("Компания")

    with pytest.raises(KeyError, match="Участник не найден"):
        companies.delete_participant(company["company_id"], "f" * 32)


def test_unknown_company_or_participant_raises_key_error(company_file):
    company = companies.create_company("Компания")
    with pytest.raises(KeyError):
        companies.update_company("f" * 32, "Другая")
    with pytest.raises(KeyError):
        companies.add_participant("f" * 32, "Аня", "Комедия")
    with pytest.raises(KeyError):
        companies.update_participant(
            company["company_id"], "f" * 32, "Аня", "Комедия"
        )


@pytest.mark.parametrize(
    "company_name, person_name, wishes",
    [("  ", "Аня", "Комедия"), ("К" * 101, "Аня", "Комедия"),
     ("Кино", "  ", "Комедия"), ("Кино", "А" * 41, "Комедия"),
     ("Кино", "Аня", " "), ("Кино", "Аня", "П" * 501)],
)
def test_empty_or_overlong_fields_are_rejected(
    company_file, company_name, person_name, wishes
):
    if company_name.strip() and len(company_name.strip()) <= 100:
        company = companies.create_company(company_name)
    else:
        with pytest.raises(ValueError):
            companies.create_company(company_name)
        return

    with pytest.raises(ValueError):
        companies.add_participant(
            company["company_id"], person_name, wishes
        )


def test_corrupt_json_is_not_replaced(company_file):
    original = "{невалидный JSON"
    company_file.write_text(original, encoding="utf-8")

    with pytest.raises(companies.CompanyStoreError):
        companies.list_companies()

    assert company_file.read_text(encoding="utf-8") == original


def test_invalid_utf8_store_is_reported_without_replacement(company_file):
    original = b"\xff\xfebroken"
    company_file.write_bytes(original)

    with pytest.raises(companies.CompanyStoreError):
        companies.list_companies()

    assert company_file.read_bytes() == original


def _company_record(company_id="a" * 32, name="Кино", participants=None):
    return {
        "company_id": company_id,
        "name": name,
        "participants": participants or [],
    }


@pytest.mark.parametrize(
    "records",
    [
        [_company_record(company_id="повтор")],
        [_company_record(name="   ")],
        [_company_record(participants=[{
            "participant_id": "p" * 32, "name": "Аня", "wishes": "x" * 501
        }])],
        [_company_record(participants=[
            {"participant_id": "1" * 32, "name": "Аня", "wishes": "Комедия"},
            {"participant_id": "2" * 32, "name": " аНя ", "wishes": "Драма"},
        ])],
        [_company_record(), _company_record()],
        [_company_record(participants=[
            {"participant_id": "1" * 32, "name": str(index), "wishes": "x"}
            for index in range(9)
        ])],
    ],
)
def test_semantically_corrupt_store_is_not_overwritten(company_file, records):
    original = json.dumps(records, ensure_ascii=False).encode("utf-8")
    company_file.write_bytes(original)

    with pytest.raises(companies.CompanyStoreError):
        companies.create_company("Новая компания")

    assert company_file.read_bytes() == original


def test_company_cannot_have_more_than_eight_participants(company_file):
    company = companies.create_company("Большая компания")
    for index in range(8):
        companies.add_participant(company["company_id"], f"Участник {index}", "Кино")

    with pytest.raises(ValueError, match="8"):
        companies.add_participant(company["company_id"], "Девятый", "Кино")


def test_failed_atomic_replace_keeps_original_and_cleans_temp_file(
    company_file, monkeypatch
):
    companies.create_company("Сохранённая")
    original = company_file.read_bytes()
    temp_path = company_file.with_suffix(".tmp")
    real_replace = Path.replace

    def fail_company_replace(path, target):
        if path == temp_path:
            raise OSError("replace failed")
        return real_replace(path, target)

    monkeypatch.setattr(Path, "replace", fail_company_replace)

    with pytest.raises(companies.CompanyStoreError):
        companies.create_company("Не записана")

    assert company_file.read_bytes() == original
    assert not temp_path.exists()


def test_company_api_creates_lists_and_edits_profiles(company_file):
    client = TestClient(main.app)

    assert client.get("/api/companies").json() == []
    created = client.post("/api/companies", json={"name": "Наши"})
    assert created.status_code == 201
    company = created.json()
    assert company["participants"] == []

    added = client.post(
        f"/api/companies/{company['company_id']}/participants",
        json={"name": "Аня", "wishes": "Комедия"},
    )
    assert added.status_code == 201
    participant = added.json()
    duplicate = client.post(
        f"/api/companies/{company['company_id']}/participants",
        json={"name": "аня", "wishes": "Драма"},
    )
    assert duplicate.status_code == 422
    changed = client.patch(
        f"/api/companies/{company['company_id']}/participants/{participant['participant_id']}",
        json={"name": "Аня", "wishes": "Фантастика"},
    )
    assert changed.status_code == 200
    renamed = client.patch(
        f"/api/companies/{company['company_id']}", json={"name": "Друзья"}
    )
    assert renamed.status_code == 200
    saved = client.get("/api/companies").json()[0]
    assert saved["name"] == "Друзья"
    assert saved["participants"][0]["wishes"] == "Фантастика"


def test_company_api_deletes_participant_and_its_preferences(company_file):
    client = TestClient(main.app)
    company = companies.create_company("Друзья")
    participant = companies.add_participant(
        company["company_id"], "Аня", "Лёгкая комедия"
    )

    response = client.delete(
        f"/api/companies/{company['company_id']}/participants/"
        f"{participant['participant_id']}"
    )

    assert response.status_code == 200
    assert response.json() == participant
    assert client.get("/api/companies").json()[0]["participants"] == []
    missing = client.delete(
        f"/api/companies/{company['company_id']}/participants/"
        f"{participant['participant_id']}"
    )
    assert missing.status_code == 404


def test_company_api_returns_not_found_and_validation_errors(company_file):
    client = TestClient(main.app)
    missing_id = "f" * 32

    assert client.patch(
        f"/api/companies/{missing_id}", json={"name": "Чужая"}
    ).status_code == 404
    assert client.post("/api/companies", json={"name": "   "}).status_code == 422
    assert client.post("/api/companies", json={"name": "x" * 101}).status_code == 422


def test_group_match_loads_only_the_selected_company_roster(
    company_file, monkeypatch, tmp_path
):
    client = TestClient(main.app)
    first = companies.create_company("Первая")
    second = companies.create_company("Вторая")
    companies.add_participant(first["company_id"], "Аня", "Комедия")
    companies.add_participant(second["company_id"], "Аня", "Фантастика")
    captured = {}

    def pick_for_group(participants, _client, **kwargs):
        captured["participants"] = participants
        return [{
            "name": participants[0]["name"],
            "wishes": participants[0]["wishes"],
            "film_id": None,
            "title": None,
            "year": None,
            "reason": "Нет вариантов",
            "sources": [],
            "candidates": [],
        }]

    monkeypatch.setattr(
        main,
        "build_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=object())),
    )
    monkeypatch.setattr(main, "pick_for_group", pick_for_group)
    monkeypatch.setattr(main, "choose_top_cards", lambda *args, **kwargs: [])
    monkeypatch.setattr(main, "save_picks", lambda *args, **kwargs: None)
    monkeypatch.setattr(main, "check_cards_availability", lambda cards: cards)
    monkeypatch.setattr(main, "create_round", lambda *args, **kwargs: captured.update(kwargs))
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path / "rounds")

    response = client.post(
        "/api/group/match",
        json={"company_id": second["company_id"], "dialog_id": "d" * 32},
    )

    assert response.status_code == 200
    assert captured["participants"] == [{"name": "Аня", "wishes": "Фантастика"}]
    assert captured["company_id"] == second["company_id"]


def test_new_session_clears_only_its_dialog_and_unfinished_round(
    company_file, monkeypatch, tmp_path
):
    client = TestClient(main.app)
    monkeypatch.setattr(main, "dialogs", {"a" * 32: [{"role": "user"}], "b" * 32: []})
    monkeypatch.setattr(confirmations, "ACTIONS_PATH", tmp_path / "actions.json")
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path / "rounds")
    company = companies.create_company("Сохраняемая компания")
    current_action = confirmations.create_action(
        "save_memory", {"name": "Аня", "text": "комедии"}, "Сохранить?",
        dialog_id="a" * 32,
    )
    other_action = confirmations.create_action(
        "save_memory", {"name": "Борис", "text": "фантастика"}, "Сохранить?",
        dialog_id="b" * 32,
    )
    voting.create_round("1" * 32, ["Аня"], [{"film_id": "M04"}], company_id=company["company_id"])
    voting.create_round("2" * 32, ["Борис"], [{"film_id": "M13"}], company_id=company["company_id"])
    current_state = tmp_path / "rounds" / f"{'1' * 32}_state.json"
    other_state = tmp_path / "rounds" / f"{'2' * 32}_state.json"
    current_picks = tmp_path / "rounds" / f"{'1' * 32}_picks.md"
    other_picks = tmp_path / "rounds" / f"{'2' * 32}_picks.md"
    current_picks.write_text("current", encoding="utf-8")
    other_picks.write_text("other", encoding="utf-8")

    response = client.post(
        "/api/session/new",
        json={"dialog_id": "a" * 32, "round_id": "1" * 32},
    )

    assert response.status_code == 200
    assert "a" * 32 not in main.dialogs
    assert "b" * 32 in main.dialogs
    remaining = json.loads((tmp_path / "actions.json").read_text(encoding="utf-8"))
    assert current_action["id"] not in remaining
    assert other_action["id"] in remaining
    assert not current_state.exists() and not current_picks.exists()
    assert other_state.exists() and other_picks.read_text(encoding="utf-8") == "other"
    assert companies.list_companies()[0]["company_id"] == company["company_id"]


def test_new_session_failure_leaves_dialog_and_pending_action_intact(
    company_file, monkeypatch, tmp_path
):
    client = TestClient(main.app, raise_server_exceptions=False)
    monkeypatch.setattr(main, "dialogs", {"a" * 32: [{"role": "user"}]})
    monkeypatch.setattr(confirmations, "ACTIONS_PATH", tmp_path / "actions.json")
    action = confirmations.create_action(
        "save_memory", {"name": "Аня", "text": "комедии"}, "Сохранить?",
        dialog_id="a" * 32,
    )

    def fail_delete(*args, **kwargs):
        raise OSError("storage unavailable")

    monkeypatch.setattr(main, "delete_round", fail_delete)
    response = client.post(
        "/api/session/new",
        json={"dialog_id": "a" * 32, "round_id": "3" * 32},
    )

    assert response.status_code == 500
    assert "a" * 32 in main.dialogs
    pending = json.loads((tmp_path / "actions.json").read_text(encoding="utf-8"))
    assert action["id"] in pending


def test_new_session_returns_error_and_keeps_history_if_actions_file_is_corrupt(
    company_file, monkeypatch, tmp_path
):
    client = TestClient(main.app, raise_server_exceptions=False)
    actions_path = tmp_path / "actions.json"
    actions_path.write_text("{broken", encoding="utf-8")
    original = actions_path.read_bytes()
    monkeypatch.setattr(confirmations, "ACTIONS_PATH", actions_path)
    monkeypatch.setattr(main, "dialogs", {"c" * 32: [{"role": "user"}]})

    response = client.post("/api/session/new", json={"dialog_id": "c" * 32})

    assert response.status_code == 500
    assert "c" * 32 in main.dialogs
    assert actions_path.read_bytes() == original


def test_session_reset_cancels_a_group_match_already_in_progress(
    company_file, monkeypatch, tmp_path
):
    client = TestClient(main.app)
    company = companies.create_company("Тестовая")
    companies.add_participant(company["company_id"], "Аня", "Комедия")
    started = threading.Event()
    resume = threading.Event()

    def delayed_picker(participants, _client, **kwargs):
        started.set()
        assert resume.wait(timeout=5)
        return [{
            "name": participants[0]["name"],
            "wishes": participants[0]["wishes"],
            "film_id": None,
            "title": None,
            "year": None,
            "reason": "Нет вариантов",
            "sources": [],
            "candidates": [],
        }]

    monkeypatch.setattr(
        main,
        "build_client",
        lambda: SimpleNamespace(chat=SimpleNamespace(completions=object())),
    )
    monkeypatch.setattr(main, "pick_for_group", delayed_picker)
    monkeypatch.setattr(main, "choose_top_cards", lambda *args, **kwargs: [])
    monkeypatch.setattr(main, "check_cards_availability", lambda cards: cards)
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path / "rounds")
    dialog_id = "7" * 32

    with ThreadPoolExecutor(max_workers=1) as executor:
        match = executor.submit(
            client.post,
            "/api/group/match",
            json={"company_id": company["company_id"], "dialog_id": dialog_id},
        )
        assert started.wait(timeout=5)
        reset = client.post("/api/session/new", json={"dialog_id": dialog_id})
        resume.set()
        response = match.result(timeout=5)

    assert reset.status_code == 200
    assert response.status_code == 409
    rounds_dir = tmp_path / "rounds"
    assert not rounds_dir.exists() or not list(rounds_dir.iterdir())


def test_company_api_deletes_only_selected_company(company_file):
    client = TestClient(main.app)
    first = companies.create_company("Первая")
    second = companies.create_company("Вторая")
    companies.add_participant(first["company_id"], "Аня", "Комедия")
    other = companies.add_participant(second["company_id"], "Аня", "Драма")

    response = client.delete(f"/api/companies/{first['company_id']}")

    assert response.status_code == 200
    assert response.json()["company_id"] == first["company_id"]
    assert client.get("/api/companies").json() == [
        {**second, "participants": [other]}
    ]
    assert client.delete(f"/api/companies/{first['company_id']}").status_code == 404
