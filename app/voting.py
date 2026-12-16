"""Хранение групповых оценок и расчёт итогового рейтинга."""

from __future__ import annotations

import json
import re
import threading
from pathlib import Path

from app import picker

_lock = threading.Lock()
_ROUND_ID_RE = re.compile(r"^[0-9a-f]{32}$")


def _state_path(round_id: str, directory: Path | None = None) -> Path:
    directory = picker.ROUNDS_DIR if directory is None else directory
    return directory / f"{round_id}_state.json"


def create_round(
    round_id: str,
    participant_names: list[str],
    cards: list[dict],
    *,
    excluded_film_ids: list[str] | None = None,
    company_id: str | None = None,
    directory: Path | None = None,
) -> None:
    """Сохраняет список участников и карточек для последующих голосов."""
    state = {
        "participants": participant_names,
        "cards": [card["film_id"] for card in cards],
        "card_details": cards,
        "excluded_film_ids": list(excluded_film_ids or []),
        "ratings": {},
        "status": "rating" if cards else "empty",
    }
    if company_id is not None:
        state["company_id"] = company_id
    path = _state_path(round_id, directory)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    with _lock:
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)


def delete_round(round_id: str, *, directory: Path | None = None) -> bool:
    """Удаляет только переданный незавершённый раунд и его shortlist."""
    if not isinstance(round_id, str) or not _ROUND_ID_RE.fullmatch(round_id):
        raise ValueError("Некорректный round_id")
    state_path = _state_path(round_id, directory)
    picks_path = state_path.with_name(f"{round_id}_picks.md")
    with _lock:
        if not state_path.exists():
            if picks_path.exists():
                picks_path.unlink()
                return True
            return False
        state = json.loads(state_path.read_text(encoding="utf-8"))
        if state.get("status") not in {"rating", "empty"}:
            return False
        picks_path.unlink(missing_ok=True)
        state_path.unlink()
        return True


def submit_rating(
    round_id: str,
    name: str,
    film_id: str,
    rating: int,
    *,
    directory: Path | None = None,
) -> dict:
    """Сохраняет оценку участника и возвращает состояние рейтинга."""
    if type(rating) is not int or rating not in {1, 2, 3, 4}:
        raise ValueError("Оценка должна быть целым числом от 1 до 4")
    path = _state_path(round_id, directory)
    with _lock:
        if not path.exists():
            raise FileNotFoundError("Раунд не найден или уже удалён")
        state = json.loads(path.read_text(encoding="utf-8"))
        if film_id not in state["cards"]:
            raise ValueError("Фильм не входит в карточки этого раунда")
        participants = {person.casefold(): person for person in state["participants"]}
        participant = participants.get(name.strip().casefold())
        if participant is None:
            raise ValueError("Участник не входит в этот раунд")
        if state["status"] == "empty":
            raise ValueError("В раунде нет карточек для оценки")

        film_ratings = state["ratings"].setdefault(film_id, {})
        previous = film_ratings.get(participant)
        if previous is not None and previous != rating:
            raise ValueError("Участник уже оценил этот фильм другой оценкой")
        if state["status"] == "ranked":
            return _response(state)
        film_ratings[participant] = rating

        all_rated = all(
            set(state["ratings"].get(card_id, {})) == set(state["participants"])
            for card_id in state["cards"]
        )
        if all_rated:
            state["status"] = "ranked"

        temporary = path.with_suffix(".tmp")
        temporary.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)
        return _response(state)


def _response(state: dict) -> dict:
    completed = sum(len(ratings) for ratings in state["ratings"].values())
    total = len(state["cards"]) * len(state["participants"])
    if state["status"] != "ranked":
        return {
            "status": state["status"],
            "ranked_cards": [],
            "excluded_film_ids": list(state["excluded_film_ids"]),
            "completed_ratings": completed,
            "total_ratings": total,
        }

    ranked_cards = []
    for index, film_id in enumerate(state["cards"]):
        values = list(state["ratings"][film_id].values())
        card = dict(state["card_details"][index])
        card["average_rating"] = round(sum(values) / len(values), 2)
        card["rating_counts"] = {
            score: values.count(score) for score in (1, 2, 3, 4)
        }
        card["_sort_key"] = (-sum(values), -values.count(4), -values.count(3), index)
        ranked_cards.append(card)
    ranked_cards.sort(key=lambda card: card["_sort_key"])
    for card in ranked_cards:
        del card["_sort_key"]
    excluded = list(dict.fromkeys(state["excluded_film_ids"] + state["cards"]))
    return {
        "status": "ranked",
        "ranked_cards": ranked_cards,
        "excluded_film_ids": excluded,
        "completed_ratings": completed,
        "total_ratings": total,
    }
