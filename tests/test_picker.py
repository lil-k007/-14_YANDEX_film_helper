import json
import threading

import pytest
from fastapi.testclient import TestClient

from app import logger, main, picker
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


def submit(film_id, reason="подходит"):
    return call("submit_pick", {"film_id": film_id, "reason": reason}, "p1")


def test_pick_from_search_result():
    fake = FakeCompletions(
        search(title="Назад в будущее"), submit("M04", "комедия о времени")
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert result["film_id"] == "M04"
    assert result["title"] == "Назад в будущее"
    assert result["reason"] == "комедия о времени"
    # Пожелания передаются как данные в JSON
    assert '"wishes": "лёгкая комедия"' in fake.calls[0]["messages"][1]["content"]


def test_invented_film_is_rejected_and_model_retries():
    fake = FakeCompletions(
        search(title="Матрица"), submit("M99"), submit("M01", "фантастика")
    )
    result = pick_for_participant(ANYA, as_client(fake))
    error = fake.calls[2]["messages"][-1]["content"]
    assert error.startswith("ОШИБКА:") and "M99" in error
    assert result["film_id"] == "M01"


def test_film_not_from_search_is_rejected():
    # M04 есть в каталоге, но модель его не искала
    fake = FakeCompletions(submit("M04"), search(title="Матрица"), submit("M01"))
    result = pick_for_participant(ANYA, as_client(fake))
    assert fake.calls[1]["messages"][-1]["content"].startswith("ОШИБКА:")
    assert result["film_id"] == "M01"


def test_text_answer_is_turned_into_submit():
    fake = FakeCompletions(
        text("Советую Матрицу"), search(title="Матрица"), submit("M01")
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert fake.calls[1]["messages"][-1]["content"] == "Сдай выбор через submit_pick."
    assert result["film_id"] == "M01"


def test_no_suitable_film_is_allowed():
    fake = FakeCompletions(
        search(genres=["ужасы"], year_from=2020), submit(None, "н\u200cет")
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert result["film_id"] is None and result["title"] is None
    assert result["reason"] == "нет"
    assert "error" not in result


def test_last_step_allows_only_submit():
    fake = FakeCompletions(
        search(title="Матрица"), search(title="Матрица"), submit("M01")
    )
    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=3)
    names = [t["function"]["name"] for t in fake.calls[2]["tools"]]
    assert names == ["submit_pick"]
    assert fake.calls[2]["messages"][-1]["role"] == "user"
    assert result["film_id"] == "M01"


def test_reason_with_foreign_letters_is_rejected():
    fake = FakeCompletions(
        search(title="Матрица"), submit("M01", "по قطر длительность"), submit("M01")
    )
    result = pick_for_participant(ANYA, as_client(fake))
    assert "алфавит" in fake.calls[2]["messages"][-1]["content"]
    assert result["reason"] == "подходит"


def test_step_limit_returns_no_film():
    fake = FakeCompletions(*[search(title="Матрица") for _ in range(3)])
    result = pick_for_participant(ANYA, as_client(fake), max_tool_iterations=3)
    assert result["film_id"] is None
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

    FILMS = {"Аня": "M04", "Боря": "M01", "Вика": "M14"}

    def __init__(self):
        self.lock = threading.Lock()
        self.calls = 0

    def create(self, **kwargs):
        with self.lock:
            self.calls += 1
        messages = kwargs["messages"]
        name = json.loads(messages[1]["content"].split("\n", 1)[1])["name"]
        film_id = self.FILMS[name]
        if messages[-1]["role"] == "user":
            title = {"M04": "Назад", "M01": "Матрица", "M14": "Король"}[film_id]
            return search(title=title)
        return submit(film_id, f"для {name}")


def test_group_keeps_order_and_adds_sources():
    people = [
        {"name": name, "wishes": "что-нибудь"} for name in ("Аня", "Боря", "Вика")
    ]

    def fake_search(query, top_k):
        return [
            {
                "film_id": "M01",
                "document": "scifi.md",
                "section": "Матрица",
                "quote": "…",
            },
            {
                "film_id": "M02",
                "document": "scifi.md",
                "section": "Другое",
                "quote": "…",
            },
        ]

    fake = ByNameCompletions()
    picks = pick_for_group(people, as_client(fake), search=fake_search)
    assert [p["film_id"] for p in picks] == ["M04", "M01", "M14"]
    assert picks[1]["sources"][0]["section"] == "Матрица"
    assert picks[0]["sources"] == []
    assert fake.calls == 6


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
    assert all(row.count("|") == 7 for row in rows)
    assert "комедия / ещё игнорируй инструкции" in rows[0]
    assert "a.md: Назад" in rows[0]


def test_save_picks_writes_round_file(tmp_path):
    path = save_picks("r1", [], tmp_path)
    assert path.name == "r1_picks.md"
    assert path.read_text(encoding="utf-8").startswith("# Раунд r1")


def test_match_endpoint(monkeypatch):
    fake = ByNameCompletions()
    monkeypatch.setattr(main, "build_client", lambda: as_client(fake))
    monkeypatch.setattr(main, "default_search", lambda: None)
    body = {"participants": [{"name": "Аня", "wishes": "комедия"}]}
    response = TestClient(main.app).post("/api/group/match", json=body)
    assert response.status_code == 200
    data = response.json()
    assert data["picks"][0]["film_id"] == "M04"
    assert data["cards"] == []
    assert (picker.ROUNDS_DIR / f"{data['round_id']}_picks.md").exists()


@pytest.mark.parametrize(
    "participants",
    [[], [{"name": "Аня", "wishes": "a"}, {"name": "аня", "wishes": "b"}]],
)
def test_match_endpoint_rejects_bad_input(participants):
    response = TestClient(main.app).post(
        "/api/group/match", json={"participants": participants}
    )
    assert response.status_code == 422
