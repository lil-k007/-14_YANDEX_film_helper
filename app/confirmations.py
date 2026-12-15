from collections.abc import Callable
from uuid import uuid4

_ACTIONS: dict[str, dict] = {}
_HANDLERS: dict[str, Callable[[dict], dict]] = {}


def register_handler(kind: str, handler: Callable[[dict], dict]) -> None:
    _HANDLERS[kind] = handler


def create_action(kind: str, payload: dict, description: str) -> dict:
    action_id = uuid4().hex
    _ACTIONS[action_id] = {"kind": kind, "payload": dict(payload)}
    return {"id": action_id, "description": description}


def confirm_action(action_id: str, approved: bool) -> dict:
    action = _ACTIONS.pop(action_id, None)
    if action is None:
        return {"status": "unknown"}
    if not approved:
        return {"status": "rejected"}
    handler = _HANDLERS.get(action["kind"])
    if handler is None:
        return {"status": "unsupported"}
    return {"status": "done", "result": handler(action["payload"])}
