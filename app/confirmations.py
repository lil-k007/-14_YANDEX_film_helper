"""Одноразовые действия, которые выполняются только после подтверждения."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from uuid import uuid4

from app.memory import add_memory

ROOT = Path(__file__).resolve().parents[1]
ACTIONS_PATH = ROOT / "data" / "pending_actions.json"
_lock = threading.RLock()


def create_action(kind: str, payload: dict, description: str) -> dict:
    """Сохраняет действие и возвращает идентификатор и текст подтверждения."""
    if kind != "save_memory":
        raise ValueError("Неизвестный тип подтверждаемого действия")
    if not isinstance(payload, dict) or set(payload) != {"name", "text"}:
        raise ValueError("Для памяти нужны только name и text")
    name = payload["name"].strip() if isinstance(payload["name"], str) else ""
    text = payload["text"].strip() if isinstance(payload["text"], str) else ""
    if not name or len(name) > 40 or not text or len(text) > 500:
        raise ValueError("Имя или текст памяти имеют неверную длину")
    payload = {"name": name, "text": text}
    action_id = uuid4().hex
    with _lock:
        actions = _read()
        actions[action_id] = {"kind": kind, "payload": payload}
        _write(actions)
    return {"id": action_id, "description": description}


def confirm_action(action_id: str, approved: bool) -> dict:
    """Удаляет pending action до выполнения: повторно выполнить его нельзя."""
    with _lock:
        actions = _read()
        action = actions.pop(action_id, None)
        if action is None:
            raise KeyError("Действие не найдено или уже обработано")
        _write(actions)

    if not approved:
        return {"status": "rejected"}
    if action["kind"] == "save_memory":
        payload = action["payload"]
        record = add_memory(payload["name"], payload["text"])
        return {"status": "confirmed", "record": record}
    raise ValueError("Неизвестный тип подтверждаемого действия")


def _read() -> dict:
    try:
        return json.loads(ACTIONS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write(actions: dict) -> None:
    ACTIONS_PATH.parent.mkdir(parents=True, exist_ok=True)
    temporary = ACTIONS_PATH.with_suffix(".tmp")
    temporary.write_text(json.dumps(actions, ensure_ascii=False), encoding="utf-8")
    temporary.replace(ACTIONS_PATH)
