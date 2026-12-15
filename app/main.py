"""HTTP API приложения. Формат запросов описан в docs/api_contract.md."""

from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from openai import OpenAIError
from pydantic import BaseModel, Field

from app.agent import run_agent_turn
from app.config import build_client
from app.llm import LoggingCompletions
from app.parser import as_client
from app.routes_memory import router as memory_router

app = FastAPI(title="Film Helper")
app.include_router(memory_router)

# История живёт в памяти процесса: после перезапуска диалоги начинаются заново
MAX_DIALOGS = 200
MAX_USER_TURNS = 10
dialogs: dict[str, list] = {}


def trim_history(messages: list) -> list:
    """Оставляет system и последние ходы, не разрывая вызовы инструментов."""
    turns = [i for i, message in enumerate(messages) if message["role"] == "user"]
    if len(turns) <= MAX_USER_TURNS:
        return messages
    return [messages[0], *messages[turns[-MAX_USER_TURNS] :]]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    # Пустой dialog_id означает новый диалог
    dialog_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


class Source(BaseModel):
    document: str
    page: int | None = None
    section: str | None = None
    quote: str


class PendingAction(BaseModel):
    id: str
    description: str


class ChatResponse(BaseModel):
    dialog_id: str
    answer: str
    sources: list[Source] = []
    pending_action: PendingAction | None = None
    usage: dict[str, int]


@app.get("/api/health")
def health() -> dict:
    """Проверка, что сервер запущен."""
    return {"status": "ok"}


@app.post("/api/chat")
def chat(request: ChatRequest) -> ChatResponse:
    """Принимает сообщение и возвращает ответ агента."""
    dialog_id = request.dialog_id or uuid4().hex
    try:
        client = build_client()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    completions = LoggingCompletions(
        client.chat.completions, agent="film_agent", dialog_id=dialog_id
    )
    try:
        result = run_agent_turn(
            request.message,
            as_client(completions),
            history=dialogs.get(dialog_id),
            dialog_id=dialog_id,
        )
    except (OpenAIError, ValueError) as exc:
        raise HTTPException(
            status_code=503, detail="Модель сейчас недоступна, попробуйте позже"
        ) from exc
    if not result.get("error"):
        if dialog_id not in dialogs and len(dialogs) >= MAX_DIALOGS:
            dialogs.pop(next(iter(dialogs)))
        dialogs[dialog_id] = trim_history(result["messages"])
    return ChatResponse(
        dialog_id=dialog_id, answer=result["final_text"], usage=completions.usage
    )


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
if FRONTEND_DIR.is_dir():
    app.mount("/", StaticFiles(directory=FRONTEND_DIR, html=True), name="frontend")
