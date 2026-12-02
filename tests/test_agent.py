import json

import pytest

from app import logger
from app.agent import run_agent_turn
from app.main import MAX_USER_TURNS, trim_history
from app.parser import as_client


@pytest.fixture(autouse=True)
def temp_log(monkeypatch, tmp_path):
    """Тесты не пишут в настоящий журнал."""
    monkeypatch.setattr(logger, "LOG_FILE", tmp_path / "logs" / "events.jsonl")


class FakeCompletions:
    """Подставная модель: отдаёт заготовленные ответы по очереди."""

    def __init__(self, *responses):
        self._responses = list(responses)
        self.calls = []

    def create(self, **kwargs):
        self.calls.append({**kwargs, "messages": list(kwargs["messages"])})
        return self._responses.pop(0)


def text(content, reason="stop"):
    message = {"role": "assistant", "content": content}
    return {"choices": [{"message": message, "finish_reason": reason}]}


def tool(name, arguments):
    call = {
        "id": "t1",
        "type": "function",
        "function": {"name": name, "arguments": arguments},
    }
    message = {"role": "assistant", "tool_calls": [call]}
    return {"choices": [{"message": message, "finish_reason": "tool_calls"}]}


def test_agent_passes_search_result_to_model():
    fake = FakeCompletions(
        tool("search_films", json.dumps({"title": "Матрица"})), text("Матрица, 1999")
    )
    result = run_agent_turn("найди Матрицу", as_client(fake))
    tool_message = fake.calls[1]["messages"][-1]
    assert tool_message["tool_call_id"] == "t1"
    assert json.loads(tool_message["content"])["top3"][0]["id"] == "M01"
    assert result["final_text"] == "Матрица, 1999"


def test_history_is_sent_in_next_turn():
    fake = FakeCompletions(text("Какой жанр?"), text("Понял"))
    first = run_agent_turn("посоветуй фильм", as_client(fake))
    run_agent_turn("комедию", as_client(fake), history=first["messages"])
    roles = [message["role"] for message in fake.calls[1]["messages"]]
    assert roles == ["system", "user", "assistant", "user"]


@pytest.mark.parametrize(
    "name, arguments",
    [("delete_files", "{}"), ("search_films", "{не json"), ("search_films", "[]")],
)
def test_tool_error_does_not_break_dialog(name, arguments):
    fake = FakeCompletions(tool(name, arguments), text("Поиск не завершён"))
    result = run_agent_turn("найди фильм", as_client(fake))
    assert fake.calls[1]["messages"][-1]["content"].startswith("ОШИБКА:")
    assert result["final_text"] == "Поиск не завершён"


def test_step_limit_keeps_old_history():
    fake = FakeCompletions(*[tool("search_films", "{}") for _ in range(3)])
    history = [{"role": "system", "content": "s"}]
    result = run_agent_turn(
        "найди", as_client(fake), history=history, max_tool_iterations=3
    )
    assert result["error"] == "tool_limit"
    assert result["messages"] == history
    assert len(fake.calls) == 3


def test_cut_answer_is_an_error():
    with pytest.raises(ValueError):
        run_agent_turn("найди", as_client(FakeCompletions(text("Обрыв", "length"))))


def test_trim_history_keeps_system_and_starts_with_user():
    messages = [{"role": "system"}]
    for _ in range(MAX_USER_TURNS + 2):
        messages += [{"role": "user"}, {"role": "tool"}, {"role": "assistant"}]
    trimmed = trim_history(messages)
    assert [m["role"] for m in trimmed[:2]] == ["system", "user"]
    assert sum(m["role"] == "user" for m in trimmed) == MAX_USER_TURNS


def test_reasoning_is_not_kept_and_answer_is_stripped():
    first = tool("search_films", "{}")
    first["choices"][0]["message"]["reasoning_content"] = "длинные рассуждения"
    fake = FakeCompletions(first, text("\n\nМатрица"))
    result = run_agent_turn("найди", as_client(fake))
    assert "reasoning_content" not in fake.calls[1]["messages"][2]
    assert fake.calls[1]["messages"][2]["tool_calls"]
    assert result["final_text"] == "Матрица"


def test_blank_answer_is_an_error():
    with pytest.raises(ValueError):
        run_agent_turn("найди", as_client(FakeCompletions(text("\n\n"))))
