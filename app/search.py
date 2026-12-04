"""Жёсткая фильтрация каталога. Её выполняет код, а не модель."""

from __future__ import annotations


def validate_query(query: dict) -> dict:
    """Проверяет аргументы, которые придумала модель."""
    allowed = {"genres", "year_from", "year_to", "country", "max_duration", "title"}
    if not isinstance(query, dict) or query.keys() - allowed:
        raise ValueError("Неверные аргументы поиска")
    genres = query.get("genres") or []
    if not isinstance(genres, list) or not all(isinstance(g, str) for g in genres):
        raise ValueError("genres должен быть списком строк")
    for name in ("year_from", "year_to", "max_duration"):
        value = query.get(name)
        if value is not None and (type(value) is not int or value <= 0):
            raise ValueError(f"{name} должен быть положительным целым числом")
    for name in ("country", "title"):
        if query.get(name) is not None and not isinstance(query[name], str):
            raise ValueError(f"{name} должен быть строкой")
    return query


def _normalize(text: str) -> str:
    return text.strip().lower().replace("ё", "е")


def filter_films(query: dict, films: list[dict]) -> list[dict]:
    """Оставляет фильмы, которые подходят под все названные условия."""
    validate_query(query)
    genres = {_normalize(genre) for genre in query.get("genres") or []}
    country, title = query.get("country"), query.get("title")
    year_from, year_to = query.get("year_from"), query.get("year_to")
    max_duration = query.get("max_duration")
    result = []
    for film in films:
        # Достаточно одного жанра: полноту совпадения учтёт ранжирование
        if genres and not genres & {_normalize(g) for g in film["genres"]}:
            continue
        if year_from is not None and film["year"] < year_from:
            continue
        if year_to is not None and film["year"] > year_to:
            continue
        if country and _normalize(country) != _normalize(film["country"]):
            continue
        if max_duration is not None and film["duration_min"] > max_duration:
            continue
        if title and _normalize(title) not in _normalize(film["title"]):
            continue
        result.append(film)
    return result
