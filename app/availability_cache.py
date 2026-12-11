"""Локальный кэш результатов доступности с коротким сроком годности."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CACHE_PATH = ROOT / "data" / "availability_cache.json"
CACHE_TTL = timedelta(hours=24)
_lock = threading.Lock()


def unknown_availability() -> dict:
    return {"status": "unknown", "services": [], "checked_at": None}


def lookup_cached(film_id: str) -> dict:
    """Возвращает только свежую запись; устаревшие статусы не выдаёт за факт."""
    try:
        data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        record = data.get(film_id)
        if not isinstance(record, dict):
            return unknown_availability()
        checked_at = datetime.fromisoformat(record["checked_at"])
        if checked_at.tzinfo is None:
            checked_at = checked_at.replace(tzinfo=timezone.utc)
        if datetime.now(timezone.utc) - checked_at > CACHE_TTL:
            return unknown_availability()
        availability = record["availability"]
        if availability.get("status") not in {"available", "unavailable", "unknown"}:
            return unknown_availability()
        return availability
    except (OSError, KeyError, TypeError, ValueError):
        return unknown_availability()


def save_cached(film_id: str, availability: dict) -> None:
    """Обновляет локальный кэш атомарно после проверки MCP."""
    CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    with _lock:
        try:
            data = json.loads(CACHE_PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        data[film_id] = {
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "availability": availability,
        }
        temporary = CACHE_PATH.with_suffix(".tmp")
        temporary.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        temporary.replace(CACHE_PATH)
