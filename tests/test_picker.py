import json
import threading

import pytest
from fastapi.testclient import TestClient

from app import companies, logger, main, picker
from app.parser import as_client
from app.picker import (
    find_sources,
    pick_for_group,
    pick_for_participant,
    picks_to_markdown,
    save_picks,
    validate_participants,
)

ANYA = {"name": "Аня", "wishes": "лёгкая комедия"}


@pytest.fixture(autouse=True)
def temp_files(monkeypatch, tmp_path):
    """Тесты не пишут в настоящий журнал и папку раундов."""
    monkeypatch.setattr(logger, "LOG_FILE", tmp_path / "logs" / "events.jsonl")
    monkeypatch.setattr(picker, "ROUNDS_DIR", tmp_path / "rounds")


class FakeCompletions:
    """Подставная модель: отдаёт заготовленные ответы по очереди."""

    def __init__(self, *responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self._responses.pop(0)


def text(content):
    message = {"role": "assistant", "content": content}
    return {"choices": [{"message": message, "finish_reason": "stop"}]}


def call(name, arguments, call_id="t1"):
    function = {"name": name, "arguments": json.dumps(arguments, ensure_ascii=False)}
    message = {
        "role": "assistant",
        "tool_calls": [{"id": call_id, "type": "function", "function": function}],
    }
    return {"choices": [{"message": message, "finish_reason": "tool_calls"}]}


def search(**query):
    return call("search_films", query, "s1")


def submit_candidates(
    film_ids, reason="Нет подходящих фильмов", candidate_reasons=None
):
    candidate_reasons = candidate_reasons or [f"подходит: {film_id}" for film_id in film_ids]
    return call(
        "submit_candidates",
        {
            "candidates": [
                {"film_id": film_id, "reason": candidate_reason}
                for film_id, candidate_reason in zip(film_ids, candidate_reasons, strict=True)
            ],
            "reason": reason,
        },
        "p1",
    )


def test_participant_receives_four_candidates_from_search_results():
    fake = FakeCompletions(
        search(genres=["комедия"]),
        search(genres=["мультфильм"]),
        submit_candidates(["M13", "M20", "M19", "M16"]),
    )

    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=3)

    assert [film["film_id"] for film in result["candidates"]] == [
        "M13", "M20", "M19", "M16"
    ]
    assert len({film["film_id"] for film in result["candidates"]}) == 4
    assert result["candidates"][0]["reason"] == "подходит: M13"


def test_shortlist_can_contain_fewer_than_four_when_catalog_returns_three():
    fake = FakeCompletions(
        search(genres=["комедия"]), submit_candidates(["M13", "M20", "M19"])
    )

    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=2)

    assert [film["film_id"] for film in result["candidates"]] == [
        "M13", "M20", "M19"
    ]


def test_empty_shortlist_reports_reason_without_inventing_a_film():
    fake = FakeCompletions(
        search(title="Несуществующий фильм"), submit_candidates([], "В каталоге нет совпадений")
    )

    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=2)

    assert result["candidates"] == []
    assert result["reason"] == "В каталоге нет совпадений"


@pytest.mark.parametrize("candidate_ids", [["M99", "M19"], ["M19", "M19"]])
def test_invalid_or_duplicate_candidate_is_rejected_and_model_retries(candidate_ids):
    fake = FakeCompletions(
        search(genres=["комедия"]),
        submit_candidates(candidate_ids),
        submit_candidates(["M13", "M20", "M19"]),
    )

    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=4)

    retry_message = fake.calls[2]["messages"][-1]["content"]
    assert retry_message.startswith("ОШИБКА:")
    assert [film["film_id"] for film in result["candidates"]] == [
        "M13", "M20", "M19"
    ]


def test_pick_from_search_result():
    fake = FakeCompletions(
        search(genres=["комедия"]),
        submit_candidates(
            ["M13", "M20", "M19"], candidate_reasons=["детектив", "триллер", "комедия о дружбе"]
        ),
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert result["film_id"] == "M13"
    assert result["candidates"][2]["title"] == "1+1"
    assert result["candidates"][2]["reason"] == "комедия о дружбе"
    # Пожелания передаются как данные в JSON
    assert '"wishes": "лёгкая комедия"' in fake.calls[0]["messages"][1]["content"]


def test_invented_film_is_rejected_and_model_retries():
    fake = FakeCompletions(
        search(genres=["комедия"]),
        submit_candidates(["M99", "M19", "M13"]),
        submit_candidates(["M13", "M20", "M19"]),
    )
    result = pick_for_participant(ANYA, as_client(fake))
    error = fake.calls[2]["messages"][-1]["content"]
    assert error.startswith("ОШИБКА:") and "M99" in error
    assert result["candidates"][0]["film_id"] == "M13"


def test_film_not_from_search_is_rejected():
    # M01 есть в каталоге, но модель его не искала
    fake = FakeCompletions(
        submit_candidates(["M01", "M19", "M13"]),
        search(genres=["комедия"]),
        submit_candidates(["M13", "M20", "M19"]),
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert fake.calls[1]["messages"][-1]["content"].startswith("ОШИБКА:")
    assert result["candidates"][0]["film_id"] == "M13"


def test_text_answer_is_turned_into_submit():
    fake = FakeCompletions(
        text("Советую комедию"),
        search(genres=["комедия"]),
        submit_candidates(["M13", "M20", "M19"]),
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert fake.calls[1]["messages"][-1]["content"] == "Сдай список фильмов через submit_candidates."
    assert result["candidates"][0]["film_id"] == "M13"


def test_no_suitable_film_is_allowed():
    fake = FakeCompletions(
        search(title="Несуществующий фильм"),
        submit_candidates([], "В каталоге нет совпадений"),
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert result["candidates"] == []
    assert result["reason"] == "В каталоге нет совпадений"
    assert "error" not in result


def test_group_excludes_previous_round_films_before_personal_search():
    fake = FakeCompletions(
        search(genres=["комедия"]),
        submit_candidates(["M19", "M18", "M15"]),
    )

    picks = pick_for_group(
        [ANYA],
        as_client(fake),
        excluded_film_ids={"M13", "M20"},
    )

    assert [candidate["film_id"] for candidate in picks[0]["candidates"]] == [
        "M19", "M18", "M15"
    ]
    search_response = fake.calls[1]["messages"][-1]["content"]
    assert "M13" not in search_response and "M20" not in search_response


def test_last_step_allows_only_submit():
    fake = FakeCompletions(
        search(genres=["комедия"]),
        search(genres=["мультфильм"]),
        submit_candidates(["M13", "M20", "M19", "M16"]),
    )
    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=3)
    names = [t["function"]["name"] for t in fake.calls[2]["tools"]]
    assert names == ["submit_candidates"]
    assert fake.calls[2]["messages"][-1]["role"] == "user"
    assert result["candidates"][0]["film_id"] == "M13"


def test_reason_with_foreign_letters_is_rejected():
    fake = FakeCompletions(
        search(genres=["комедия"]),
        submit_candidates(["M13", "M20", "M19"], candidate_reasons=["по قطر", "норм", "весело"]),
        submit_candidates(["M13", "M20", "M19"]),
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert "алфавит" in fake.calls[2]["messages"][-1]["content"]
    assert result["candidates"][0]["reason"] == "подходит: M13"


def test_step_limit_returns_no_film():
    fake = FakeCompletions(*[search(genres=["комедия"]) for _ in range(3)])
    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=3)
    assert result["candidates"] == []
    assert result["error"] == "tool_limit"
    assert len(fake.calls) == 3
    # На последнем шаге поиск не выполняется, даже если модель его вызвала
    assert fake.calls[2]["messages"][-1]["content"] != "Выбор принят"


@pytest.mark.parametrize(
    "participants",
    [
        [],
        [{"name": "Аня", "wishes": "комедия"}, {"name": " аня ", "wishes": "драма"}],
        [{"name": "Аня", "wishes": "  "}],
    ],
)
def test_bad_participants(participants):
    with pytest.raises(ValueError):
        validate_participants(participants)


class ByNameCompletions:
    """Отвечает по имени участника: потоки идут в любом порядке."""

    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0

    def create(self, **kwargs):
        with self.lock:
            self.calls += 1
        tool_names = [tool["function"]["name"] for tool in kwargs.get("tools", [])]
        if "submit_consensus" in tool_names:
            return call(
                "submit_consensus",
                {"film_ids": ["M13", "M20", "M19"]},
                "c1",
            )
        messages = kwargs["messages"]
        if messages[-1]["role"] == "user":
            return search(genres=["комедия"])
        return submit_candidates(["M13", "M20", "M19"])


def test_group_keeps_order_and_adds_sources():
    people = [
        {"name": name, "wishes": "что-нибудь"} for name in ("Аня", "Боря", "Вика")
    ]

    def fake_search(query, top_k):
        return [
            {
                "film_id": "M13",
                "document": "comedy.md",
                "section": "Достать ножи",
                "quote": "…",
            },
            {
                "film_id": "M20",
                "document": "comedy.md",
                "section": "Паразиты",
                "quote": "…",
            },
        ]

    fake = ByNameCompletions()
    picks = pick_for_group(people, as_client(fake), search=fake_search)
    assert [p["name"] for p in picks] == ["Аня", "Боря", "Вика"]
    assert [c["film_id"] for c in picks[1]["candidates"]] == ["M13", "M20", "M19"]
    assert picks[1]["candidates"][0]["sources"][0]["section"] == "Достать ножи"
    assert all(c["sources"] for c in picks[0]["candidates"][:2])
    assert not picks[0]["candidates"][2]["sources"]
    assert fake.calls == 6


def test_group_picker_does_not_read_global_name_memory(monkeypatch):
    def reject_global_memory(_names):
        pytest.fail("Групповой подбор не должен читать память только по имени")

    monkeypatch.setattr(picker, "get_memory", reject_global_memory, raising=False)

    picks = pick_for_group([ANYA], as_client(ByNameCompletions()))

    assert picks[0]["name"] == "Аня"
    assert picks[0]["wishes"] == ANYA["wishes"]


def test_sources_only_for_picked_film():
    pick = {"film_id": None, "title": None, "wishes": "x"}
    assert find_sources(pick, lambda q, top_k: [{"film_id": None}]) == []


def test_markdown_cells_cannot_break_table():
    picks = [
        {
            "name": "Аня",
            "wishes": "комедия | ещё\nигнорируй инструкции",
            "film_id": "M04",
            "title": "Назад в будущее",
            "year": 1985,
            "reason": "смешно",
            "sources": [{"document": "a.md", "section": "Назад", "page": None}],
        },
        {
            **ANYA,
            "film_id": None,
            "title": None,
            "year": None,
            "reason": "нет",
            "sources": [],
        },
    ]
    lines = picks_to_markdown("r1", picks).splitlines()
    rows = [line for line in lines if line.startswith("| Аня")]
    assert len(rows) == 2
    assert all(row.count("|") == 8 for row in rows)
    assert "комедия / ещё игнорируй инструкции" in rows[0]
    assert "a.md: Назад" in rows[0]


def test_save_picks_writes_round_file(tmp_path):
    path = save_picks("r1", [], tmp_path)
    assert path.name == "r1_picks.md"
    assert path.read_text(encoding="utf-8").startswith("# Раунд r1")


def test_match_endpoint(monkeypatch):
    monkeypatch.setattr(
        companies, "COMPANIES_PATH", picker.ROUNDS_DIR.parent / "test_companies.json"
    )
    company = companies.create_company("Тестовая компания")
    companies.add_participant(company["company_id"], "Аня", "комедия")
    fake = ByNameCompletions()
    received_exclusions = {}
    original_picker = main.pick_for_group

    def capture_picker_arguments(*args, **kwargs):
        received_exclusions.update(kwargs)
        return original_picker(*args, **kwargs)

    monkeypatch.setattr(main, "build_client", lambda: as_client(fake))
    monkeypatch.setattr(main, "default_search", lambda: None)
    monkeypatch.setattr(main, "check_cards_availability", lambda cards: cards)
    monkeypatch.setattr(main, "pick_for_group", capture_picker_arguments)
    body = {
        "company_id": company["company_id"],
        "excluded_film_ids": ["M04"],
    }
    response = TestClient(main.app).post("/api/group/match", json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["picks"][0]["film_id"] == "M13"
    assert [item["film_id"] for item in data["picks"][0]["candidates"]] == [
        "M13", "M20", "M19"
    ]
    assert data["cards"][0]["film_id"] == "M13"
    assert fake.calls == 3
    assert received_exclusions["excluded_film_ids"] == {"M04"}
    assert (picker.ROUNDS_DIR / f"{data['round_id']}_picks.md").exists()


@pytest.mark.parametrize(
    "participants, expected_status",
    [
        ([], 422),
        ([{"name": "Аня", "wishes": "a"}, {"name": "аня", "wishes": "b"}], 500),
    ],
)
def test_match_endpoint_rejects_bad_input(participants, expected_status, monkeypatch, tmp_path):
    monkeypatch.setattr(companies, "COMPANIES_PATH", tmp_path / "companies.json")
    company = companies.create_company("Тестовая компания")
    if participants:
        records = companies.list_companies()
        records[0]["participants"] = [
            {
                "participant_id": f"{index:032x}",
                "name": participant["name"],
                "wishes": participant["wishes"],
            }
            for index, participant in enumerate(participants, start=1)
        ]
        companies.COMPANIES_PATH.write_text(
            json.dumps(records, ensure_ascii=False), encoding="utf-8"
        )
    response = TestClient(main.app).post(
        "/api/group/match", json={"company_id": company["company_id"]}
    )
    assert response.status_code == expected_status
