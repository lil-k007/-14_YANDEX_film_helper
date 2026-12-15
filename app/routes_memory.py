from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app import memory
from app.confirmations import confirm_action, register_handler

router = APIRouter()


class ConfirmRequest(BaseModel):
    action_id: str = Field(min_length=1, max_length=64)
    approved: bool


class MemoryUpdate(BaseModel):
    text: str = Field(min_length=1, max_length=500)


def _apply_memory(payload: dict) -> dict:
    name = str(payload.get("name", "")).strip()
    text = str(payload.get("text", "")).strip()
    if not name or not text:
        return {"error": "invalid_payload"}
    return memory.add_memory(name, text)


register_handler("memory_add", _apply_memory)


@router.post("/api/confirm")
def confirm(request: ConfirmRequest) -> dict:
    return confirm_action(request.action_id, request.approved)


@router.get("/api/memory")
def read_memory() -> list[dict]:
    return memory.list_memory()


@router.put("/api/memory/{record_id}")
def edit_memory(record_id: str, update: MemoryUpdate) -> dict:
    record = memory.update_memory(record_id, update.text)
    if record is None:
        raise HTTPException(status_code=404, detail="Запись не найдена")
    return record


@router.delete("/api/memory/{record_id}")
def remove_memory(record_id: str) -> dict:
    if not memory.delete_memory(record_id):
        raise HTTPException(status_code=404, detail="Запись не найдена")
    return {"status": "deleted"}
