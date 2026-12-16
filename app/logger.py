"""Журнал событий: одна строка JSON на событие в logs/events.jsonl.

Тексты сообщений и ключи сюда не передаём, только служебные данные.
"""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path

LOG_FILE = Path(__file__).resolve().parent.parent / "logs" / "events.jsonl"
_lock = threading.Lock()


def log_event(event: str, **fields) -> None:
    """Дописывает событие в журнал."""
    LOG_FILE.parent.mkdir(exist_ok=True)
    record = {"time": datetime.now(timezone.utc).isoformat(), "event": event, **fields}
    with _lock, LOG_FILE.open("a", encoding="utf-8") as file:
        file.write(json.dumps(record, ensure_ascii=False) + "\n")
