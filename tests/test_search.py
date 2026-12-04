import pytest

from app.films_data import FILMS
from app.tools import execute_search_films


def test_all_conditions_are_applied():
    result = execute_search_films(
        {"genres": ["фантастика"], "year_to": 1990, "max_duration": 120}, FILMS
    )
    assert [film["title"] for film in result["top3"]] == ["Назад в будущее", "Чужой"]


def test_more_matching_genres_go_first():
    result = execute_search_films({"genres": ["фантастика", "ужасы"]}, FILMS)
    assert result["top3"][0]["title"] == "Чужой"
    assert len(result["top3"]) == 3


def test_title_ignores_case_and_yo():
    result = execute_search_films({"title": "крестный"}, FILMS)
    assert [film["id"] for film in result["top3"]] == ["M09"]


def test_empty_result_is_not_an_error():
    assert execute_search_films({"country": "Италия"}, FILMS) == {
        "candidates_count": 0,
        "top3": [],
    }


@pytest.mark.parametrize(
    "query", [[], {"path": "/etc"}, {"genres": "драма"}, {"year_from": "1990"}]
)
def test_bad_arguments_are_rejected(query):
    with pytest.raises(ValueError):
        execute_search_films(query, FILMS)
