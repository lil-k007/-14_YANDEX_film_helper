"""Инструменты агента: описание для модели и выполнение в коде."""

from __future__ import annotations

from app.films_data import GENRES
from app.ranking import rank_top_n
from app.search import filter_films

SEARCH_FILMS_TOOL = {
    "type": "function",
    "function": {
        "name": "search_films",
        "description": "Ищет фильмы в учебном каталоге и возвращает топ-3. "
        "Фильтрация и ранжирование выполняются в коде. Передавай только условия, "
        "которые назвал пользователь, остальные поля пропускай.",
        "parameters": {
            "type": "object",
            "properties": {
                "genres": {
                    "type": "array",
                    "items": {"type": "string", "enum": GENRES},
                    "description": "Жанры, подойдёт совпадение хотя бы одного",
                },
                "year_from": {"type": "integer", "description": "Не раньше года"},
                "year_to": {"type": "integer", "description": "Не позже года"},
                "country": {"type": "string", "description": "Например, Франция"},
                "max_duration": {
                    "type": "integer",
                    "description": "Максимальная длительность в минутах",
                },
                "title": {"type": "string", "description": "Название или его часть"},
            },
            "additionalProperties": False,
        },
    },
}


def execute_search_films(tool_input: dict, films: list[dict]) -> dict:
    """Фильтрует каталог и отдаёт три лучших варианта."""
    candidates = filter_films(tool_input, films)
    top3 = rank_top_n(candidates, tool_input.get("genres") or [])
    return {"candidates_count": len(candidates), "top3": top3}
