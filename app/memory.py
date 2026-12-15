import json
from pathlib import Path
from uuid import uuid4

DATA_FILE = Path(__file__).resolve().parent.parent / "data" / "memory.json"


def _is_record(value: object) -> bool:
    return (
        isinstance(value, dict)
        and isinstance(value.get("id"), str)
        and isinstance(value.get("name"), str)
        and isinstance(value.get("text"), str)
    )


def _load() -> list[dict]:
    try:
        raw = DATA_FILE.read_text(encoding="utf-8")
    except (FileNotFoundError, OSError):
        return []
    try:
        records = json.loads(raw)
    except json.JSONDecodeError:
        return []
    if not isinstance(records, list):
        return []
    return [record for record in records if _is_record(record)]


def _save(records: list[dict]) -> None:
    DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
    DATA_FILE.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )


def list_memory() -> list[dict]:
    return _load()


def get_memory(names: list[str]) -> list[dict]:
    wanted = {name.strip().casefold() for name in names}
    if not wanted:
        return []
    return [record for record in _load() if record["name"].strip().casefold() in wanted]


def add_memory(name: str, text: str) -> dict:
    records = _load()
    record = {"id": uuid4().hex, "name": name.strip(), "text": text.strip()}
    records.append(record)
    _save(records)
    return record


def update_memory(record_id: str, text: str) -> dict | None:
    records = _load()
    for record in records:
        if record["id"] == record_id:
            record["text"] = text.strip()
            _save(records)
            return record
    return None


def delete_memory(record_id: str) -> bool:
    records = _load()
    remaining = [record for record in records if record["id"] != record_id]
    if len(remaining) == len(records):
        return False
    _save(remaining)
    return True
