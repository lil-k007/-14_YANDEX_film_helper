"""Обёртка над вызовом модели: пишет в журнал время, токены и ошибки."""

import threading
import time
from typing import Any

from app.logger import log_event
from app.parser import read_field


class LoggingCompletions:
    """Передаёт запрос дальше и считает известный расход токенов."""

    def __init__(self, inner_completions: Any, *, agent: str, dialog_id: str):
        self._inner = inner_completions
        self._agent = agent
        self._dialog_id = dialog_id
        self.usage = {"prompt_tokens": 0, "completion_tokens": 0}
        # Подборщик зовёт модель из нескольких потоков сразу
        self._lock = threading.Lock()

    def create(self, **kwargs: Any) -> Any:
        started = time.monotonic()
        try:
            response = self._inner.create(**kwargs)
        except Exception as exc:
            # Пишем только тип: в тексте ошибки может оказаться часть ключа
            log_event(
                "llm_error",
                agent=self._agent,
                dialog_id=self._dialog_id,
                error=type(exc).__name__,
            )
            raise
        # Если API не вернул usage, в журнале будет null, а не ноль
        usage = read_field(response, "usage")
        tokens = {name: read_field(usage, name) for name in self.usage}
        with self._lock:
            for name, value in tokens.items():
                self.usage[name] += value or 0
        log_event(
            "llm_call",
            agent=self._agent,
            dialog_id=self._dialog_id,
            seconds=round(time.monotonic() - started, 2),
            **tokens,
        )
        return response
