"""Ранжирование: сначала больше совпавших жанров, затем более новые фильмы."""

from __future__ import annotations


def rank_top_n(films: list[dict], genres: list[str], n: int = 3) -> list[dict]:
    """Возвращает n лучших фильмов, порядок всегда одинаковый."""
    wanted = {genre.strip().lower() for genre in genres}
    return sorted(
        films,
        key=lambda film: (
            -len(wanted & set(film["genres"])),
            -film["year"],
            film["id"],
        ),
    )[:n]
