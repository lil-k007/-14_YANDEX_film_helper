import json

import pytest

from app import consensus, picker
from app.consensus import build_cards
from app.parser import as_client
from app.picker import save_picks


class FakeCompletions:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def create(self, **kwargs):
        self.calls.append(kwargs)
        return self.response


def selection(film_ids):
    message = {
        "role": "assistant",
        "tool_calls": [
            {
                "id": "select-1",
                "type": "function",
                "function": {
                    "name": "submit_consensus",
                    "arguments": json.dumps({"film_ids": film_ids}),
                },
            }
        ],
    }
    return {"choices": [{"message": message, "finish_reason": "tool_calls"}]}


def candidate(film_id, title, year, reason, sources=None):
    return {
        "film_id": film_id,
        "title": title,
        "year": year,
        "reason": reason,
        "sources": sources or [],
    }


def shortlists():
    source = {"document": "films.md", "section": "Комедия", "page": None, "quote": "Фрагмент"}
    return [
        {
            "name": "Аня",
            "wishes": "комедия",
            "film_id": "M13",
            "title": "Достать ножи",
            "year": 2019,
            "reason": "детектив с юмором",
            "sources": [source],
            "candidates": [
                candidate("M13", "Достать ножи", 2019, "детектив с юмором", [source]),
                candidate("M19", "1+1", 2011, "комедия о дружбе"),
            ],
            "_candidate_ids": ["M13", "M19"],
        },
        {
            "name": "Борис",
            "wishes": "фантастика",
            "film_id": "M19",
            "title": "1+1",
            "year": 2011,
            "reason": "драмеди",
            "sources": [],
            "candidates": [
                candidate("M19", "1+1", 2011, "драмеди"),
                candidate("M13", "Достать ножи", 2019, "ироничный детектив", [source]),
                candidate("M16", "ВАЛЛ-И", 2008, "мультфильм о роботе"),
            ],
            "_candidate_ids": ["M19", "M13", "M16"],
        },
    ]


def test_second_agent_selects_ordered_top_five_from_shortlists_only():
    fake = FakeCompletions(selection(["M16", "M13", "M19"]))
    choose_top_cards = getattr(consensus, "choose_top_cards", None)
    assert callable(choose_top_cards), "Согласователь должен иметь отдельный вызов агента"

    cards = choose_top_cards("a" * 32, shortlists(), as_client(fake), dialog_id="d" * 32)

    assert [card["film_id"] for card in cards] == ["M16", "M13", "M19"]
    assert cards[1]["title"] == "Достать ножи"
    assert len(cards[1]["sources"]) == 1
    assert "Аня" in cards[1]["reason"]
    assert "Сыщик расследует" in cards[1]["reason"]
    assert fake.calls[0]["tools"][0]["function"]["name"] == "submit_consensus"
    prompt_data = json.loads(fake.calls[0]["messages"][1]["content"])
    assert len(prompt_data["participants"]) == 2


@pytest.mark.parametrize(
    "film_ids",
    [
        ["M99", "M13"],
        ["M13", "M13"],
        ["M13", "M19", "M16", "M14", "M15", "M20"],
    ],
)
def test_invalid_second_agent_output_uses_only_valid_shortlist_fallback(
    film_ids, tmp_path, monkeypatch
):
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path)
    round_id = "b" * 32
    picks = shortlists()
    save_picks(round_id, picks)
    fake = FakeCompletions(selection(film_ids))
    choose_top_cards = getattr(consensus, "choose_top_cards", None)
    assert callable(choose_top_cards), "Нужен безопасный fallback второго агента"

    cards = choose_top_cards(round_id, picks, as_client(fake), dialog_id="d" * 32)

    assert cards
    assert {card["film_id"] for card in cards} <= {"M13", "M19", "M16"}
    assert "M99" not in {card["film_id"] for card in cards}
    assert len(cards) <= 5


def test_excluded_previous_cards_are_not_sent_to_consensus(tmp_path, monkeypatch):
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path)
    round_id = "e" * 32
    picks = shortlists()
    save_picks(round_id, picks)
    fake = FakeCompletions(selection(["M16", "M13"]))
    choose_top_cards = getattr(consensus, "choose_top_cards", None)
    assert callable(choose_top_cards)

    cards = choose_top_cards(
        round_id,
        picks,
        as_client(fake),
        excluded_film_ids={"M16"},
        dialog_id="d" * 32,
    )

    prompt_data = json.loads(fake.calls[0]["messages"][1]["content"])
    prompt_ids = {
        candidate["film_id"]
        for participant in prompt_data["participants"]
        for candidate in participant["candidates"]
    }
    assert "M16" not in prompt_ids
    assert "M16" not in {card["film_id"] for card in cards}


def test_empty_shortlist_pool_does_not_call_second_agent():
    fake = FakeCompletions(selection(["M13"]))
    choose_top_cards = getattr(consensus, "choose_top_cards", None)
    assert callable(choose_top_cards), "Согласователь должен обрабатывать пустой пул"

    assert choose_top_cards("c" * 32, [], as_client(fake), dialog_id="d" * 32) == []
    assert fake.calls == []


def test_consensus_ranks_shared_candidates_and_excludes_previous_cards(tmp_path):
    round_id = "a" * 32
    picks = [
        {
            "name": "Аня",
            "wishes": "комедия",
            "film_id": "M04",
            "title": "Назад в будущее",
            "year": 1985,
            "reason": "комедия о путешествии во времени",
            "_candidate_ids": ["M04", "M11"],
            "sources": [],
        },
        {
            "name": "Борис",
            "wishes": "фантастика",
            "film_id": "M11",
            "title": "Титаник",
            "year": 1997,
            "reason": "история на корабле",
            "_candidate_ids": ["M04", "M11", "M02"],
            "sources": [],
        },
    ]
    save_picks(round_id, picks, tmp_path)

    cards = build_cards(round_id, picks, directory=tmp_path)
    assert cards[0]["film_id"] == "M04"
    assert len(cards) == 3
    assert cards[0]["availability"]["status"] == "unknown"

    next_cards = build_cards(
        round_id, picks, excluded_film_ids={"M04"}, directory=tmp_path
    )
    assert "M04" not in {card["film_id"] for card in next_cards}


def test_consensus_rejects_invalid_round_id():
    import pytest

    with pytest.raises(ValueError):
        build_cards("../escape", [], directory=None)


def test_consensus_fallback_before_picks_are_saved(tmp_path, monkeypatch):
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path)
    fake = FakeCompletions(selection(["M99"]))

    cards = consensus.choose_top_cards("c" * 32, shortlists(), as_client(fake))

    assert cards
    assert {card["film_id"] for card in cards} <= {"M13", "M19", "M16"}
    assert not list(tmp_path.iterdir())


def test_local_picks_respect_exclusions_and_explain_genre():
    picks = consensus.local_picks(
        [{"name": "Аня", "wishes": "ужасы"}], {"M01"}
    )
    assert picks[0]["film_id"] == "M05"
    assert "ужасы" in picks[0]["reason"]
    assert all(c["film_id"] != "M01" for c in picks[0]["candidates"])
