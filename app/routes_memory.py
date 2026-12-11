"""Маршруты памяти и подтверждений для интерфейса."""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from app.confirmations import confirm_action
from app.memory import delete_memory, get_memory, update_memory

router = APIRouter()


class MemoryUpdate(BaseModel):
    text: str = Field(min_length=1, max_length=500)


class ConfirmRequest(BaseModel):
    action_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    approved: bool


@router.get("/api/memory")
def list_memory(names: list[str] | None = Query(default=None)) -> list[dict]:
    return get_memory(names)


@router.put("/api/memory/{record_id}")
def edit_memory(record_id: str, request: MemoryUpdate) -> dict:
    try:
        return update_memory(record_id, request.text)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/api/memory/{record_id}")
def remove_memory(record_id: str) -> dict:
    try:
        delete_memory(record_id)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"status": "deleted"}


@router.post("/api/confirm")
def confirm(request: ConfirmRequest) -> dict:
    try:
        return confirm_action(request.action_id, request.approved)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
