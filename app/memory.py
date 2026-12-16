"""Локальная память о предпочтениях участников."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from uuid import uuid4

from app.guardrails import contains_suspicious_instructions

ROOT = Path(__file__).resolve().parents[1]
MEMORY_PATH = ROOT / "data" / "memory.json"
_lock = threading.RLock()


def get_memory(names: list[str] | None = None) -> list[dict]:
    """Возвращает записи памяти, при необходимости фильтруя по именам."""
    try:
        records = json.loads(MEMORY_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if names is None:
        return records
    wanted = {name.casefold() for name in names}
    return [record for record in records if record["name"].casefold() in wanted]


def add_memory(name: str, text: str) -> dict:
    name, text = name.strip(), text.strip()
    if not name or len(name) > 40 or not text or len(text) > 500:
        raise ValueError("Имя или текст памяти имеют неверную длину")
    if contains_suspicious_instructions(text):
        raise ValueError("Текст похож на инструкцию для модели и не будет сохранён")
    record = {"id": uuid4().hex, "name": name, "text": text}
    with _lock:
        records = get_memory()
        records.append(record)
        _write(records)
    return record


def update_memory(record_id: str, text: str) -> dict:
    text = text.strip()
    if not text or len(text) > 500:
        raise ValueError("Текст должен содержать от 1 до 500 символов")
    if contains_suspicious_instructions(text):
        raise ValueError("Текст похож на инструкцию для модели и не будет сохранён")
    with _lock:
        records = get_memory()
        for record in records:
            if record["id"] == record_id:
                record["text"] = text
                _write(records)
                return record
    raise KeyError("Запись памяти не найдена")


def delete_memory(record_id: str) -> None:
    with _lock:
        records = get_memory()
        remaining = [record for record in records if record["id"] != record_id]
        if len(remaining) == len(records):
            raise KeyError("Запись памяти не найдена")
        _write(remaining)


def _write(records: list[dict]) -> None:
    MEMORY_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = MEMORY_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    temporary.replace(MEMORY_PATH)
