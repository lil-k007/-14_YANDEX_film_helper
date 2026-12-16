import json

import pytest
from fastapi.testclient import TestClient

from app import main, picker, voting


@pytest.fixture(autouse=True)
def round_directory(monkeypatch, tmp_path):
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path)


def rate(round_id, name, film_id, rating):
    submit_rating = getattr(voting, "submit_rating", None)
    assert callable(submit_rating), "должна быть функция групповой оценки"
    return submit_rating(round_id, name, film_id, rating)


def create_sample_round(round_id="a" * 32):
    voting.create_round(
        round_id,
        ["Аня", "Борис"],
        [
            {"film_id": "M04", "title": "Назад в будущее", "year": 1985},
            {"film_id": "M13", "title": "Достать ножи", "year": 2019},
            {"film_id": "M16", "title": "ВАЛЛ-И", "year": 2008},
        ],
    )
    return round_id


def test_incomplete_ratings_stay_pending_and_same_retry_is_idempotent():
    round_id = create_sample_round()

    first = rate(round_id, "Аня", "M04", 2)
    retry = rate(round_id, "Аня", "M04", 2)

    assert first["status"] == "rating"
    assert first["ranked_cards"] == []
    assert first["completed_ratings"] == 1
    assert retry["completed_ratings"] == 1
    with pytest.raises(ValueError, match="уже оценил"):
        rate(round_id, "Аня", "M04", 4)


def test_completed_round_ranks_by_average_then_counts_and_keeps_dissenting_cards():
    round_id = create_sample_round()
    ratings = {
        "Аня": {"M04": 4, "M13": 3, "M16": 1},
        "Борис": {"M04": 2, "M13": 3, "M16": 4},
    }
    result = None
    for name, person_ratings in ratings.items():
        for film_id, score in person_ratings.items():
            result = rate(round_id, name, film_id, score)

    assert result["status"] == "ranked"
    assert [card["film_id"] for card in result["ranked_cards"]] == [
        "M04", "M13", "M16"
    ]
    assert [card["average_rating"] for card in result["ranked_cards"]] == [3, 3, 2.5]
    assert result["ranked_cards"][0]["rating_counts"][4] == 1
    assert result["ranked_cards"][1]["rating_counts"][3] == 2
    assert "M16" in {card["film_id"] for card in result["ranked_cards"]}
    assert result["excluded_film_ids"] == ["M04", "M13", "M16"]


@pytest.mark.parametrize("bad_rating", [0, 5, True, 2.5])
def test_invalid_rating_is_rejected(bad_rating):
    round_id = create_sample_round()
    with pytest.raises(ValueError):
        rate(round_id, "Аня", "M04", bad_rating)


@pytest.mark.parametrize(
    ("name", "film_id"),
    [("Вика", "M04"), ("Аня", "M99")],
)
def test_rating_rejects_nonparticipant_or_noncard(name, film_id):
    round_id = create_sample_round()
    with pytest.raises(ValueError):
        rate(round_id, name, film_id, 3)


def test_empty_round_is_marked_empty():
    voting.create_round("b" * 32, ["Аня"], [])
    state = voting._response(
        json.loads((picker.ROUNDS_DIR / f"{'b' * 32}_state.json").read_text())
    )
    assert state["status"] == "empty"


def test_round_records_company_id():
    voting.create_round("d" * 32, ["Аня"], [], company_id="c" * 32)
    state = json.loads((picker.ROUNDS_DIR / f"{'d' * 32}_state.json").read_text())
    assert state["company_id"] == "c" * 32


@pytest.mark.parametrize("cards", [[{"film_id": "M04"}], []])
def test_delete_current_unfinished_round_and_its_shortlist_only(cards):
    round_id = "e" * 32
    other_id = "f" * 32
    voting.create_round(round_id, ["Аня"], cards)
    voting.create_round(other_id, ["Борис"], [{"film_id": "M13"}])
    round_state = picker.ROUNDS_DIR / f"{round_id}_state.json"
    other_state = picker.ROUNDS_DIR / f"{other_id}_state.json"
    round_picks = picker.ROUNDS_DIR / f"{round_id}_picks.md"
    other_picks = picker.ROUNDS_DIR / f"{other_id}_picks.md"
    round_picks.write_text("текущий shortlist", encoding="utf-8")
    other_picks.write_text("другая подборка", encoding="utf-8")

    assert voting.delete_round(round_id) is True
    assert not round_state.exists()
    assert not round_picks.exists()
    assert other_state.exists()
    assert other_picks.read_text(encoding="utf-8") == "другая подборка"
    assert voting.delete_round(round_id) is False


def test_delete_round_preserves_ranked_data():
    round_id = "9" * 32
    voting.create_round(
        round_id, ["Аня"], [{"film_id": "M04", "title": "Фильм", "year": 2020}]
    )
    voting.submit_rating(round_id, "Аня", "M04", 4)
    state_path = picker.ROUNDS_DIR / f"{round_id}_state.json"
    picks_path = picker.ROUNDS_DIR / f"{round_id}_picks.md"
    picks_path.write_text("итоговый shortlist", encoding="utf-8")

    assert voting.delete_round(round_id) is False
    assert json.loads(state_path.read_text())["status"] == "ranked"
    assert picks_path.read_text(encoding="utf-8") == "итоговый shortlist"


def test_delete_round_rejects_ids_that_could_escape_round_directory():
    with pytest.raises(ValueError):
        voting.delete_round("../outside")


def test_equal_average_prefers_more_good_ratings_before_original_order():
    round_id = "c" * 32
    voting.create_round(
        round_id,
        ["Аня", "Борис", "Вика", "Гоша"],
        [
            {"film_id": "M04", "title": "Назад в будущее", "year": 1985},
            {"film_id": "M13", "title": "Достать ножи", "year": 2019},
        ],
    )
    ratings_by_person = {
        "Аня": {"M04": 3, "M13": 3},
        "Борис": {"M04": 3, "M13": 3},
        "Вика": {"M04": 2, "M13": 3},
        "Гоша": {"M04": 2, "M13": 1},
    }
    result = None
    for name, scores in ratings_by_person.items():
        for film_id, score in scores.items():
            result = rate(round_id, name, film_id, score)

    assert [card["film_id"] for card in result["ranked_cards"]] == ["M13", "M04"]


def test_rating_endpoint_validates_scale_and_forwards_score():
    round_id = create_sample_round()
    response = TestClient(main.app).post(
        "/api/group/rate",
        json={"round_id": round_id, "name": "Аня", "film_id": "M04", "rating": 5},
    )
    assert response.status_code == 422

    response = TestClient(main.app).post(
        "/api/group/rate",
        json={"round_id": round_id, "name": "Аня", "film_id": "M04", "rating": 4},
    )
    assert response.status_code == 200
    assert response.json()["status"] == "rating"
