"""Разбор ответа модели: одинаково работает с объектами SDK и словарями."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any


def as_client(completions: Any) -> Any:
    """Оборачивает completions в объект с тем же интерфейсом, что у OpenAI."""
    return SimpleNamespace(chat=SimpleNamespace(completions=completions))


def read_field(source: Any, name: str, default: Any = None) -> Any:
    """Читает поле из словаря или объекта, None заменяет на default."""
    if isinstance(source, dict):
        value = source.get(name, default)
    else:
        value = getattr(source, name, default)
    return default if value is None else value


def checked_message(response: Any) -> Any:
    """Возвращает сообщение модели, если ответ завершён и не противоречив."""
    choices = read_field(response, "choices")
    if not choices:
        raise ValueError("API не вернул choices")
    message = read_field(choices[0], "message")
    reason = read_field(choices[0], "finish_reason")
    if reason not in {"stop", "tool_calls"}:
        raise ValueError(f"Незавершённый ответ: {reason}")
    if read_field(message, "refusal"):
        raise ValueError("Модель отказалась отвечать")
    if read_field(message, "tool_calls"):
        if reason != "tool_calls":
            raise ValueError("Несогласованный ответ с tool_calls")
    elif not read_field(message, "content") or reason != "stop":
        raise ValueError("В ответе нет завершённого текста")
    return message
