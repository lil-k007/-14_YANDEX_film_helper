"""HTTP API приложения. Формат запросов описан в docs/api_contract.md."""

from uuid import uuid4

from fastapi import FastAPI, HTTPException
from openai import OpenAIError
from pydantic import BaseModel, Field

from app.agent import run_agent_turn
from app.config import build_client
from app.llm import LoggingCompletions
from app.parser import as_client
from app.picker import (
    MAX_PARTICIPANTS,
    default_search,
    pick_for_group,
    save_picks,
    validate_participants,
)

app = FastAPI(title="Film Helper")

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


class Participant(BaseModel):
    name: str = Field(min_length=1, max_length=40)
    wishes: str = Field(min_length=1, max_length=500)


class MatchRequest(BaseModel):
    dialog_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    participants: list[Participant] = Field(min_length=1, max_length=MAX_PARTICIPANTS)


class Pick(BaseModel):
    name: str
    wishes: str
    film_id: str | None
    title: str | None
    year: int | None
    reason: str
    sources: list[Source] = []


class MatchResponse(BaseModel):
    dialog_id: str
    round_id: str
    picks: list[Pick]
    cards: list[dict] = []
    usage: dict[str, int]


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


@app.post("/api/group/match")
def group_match(request: MatchRequest) -> MatchResponse:
    """Подборщик: фильм каждому участнику. Согласователь появится позже."""
    participants = [person.model_dump() for person in request.participants]
    try:
        validate_participants(participants)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    dialog_id = request.dialog_id or uuid4().hex
    round_id = uuid4().hex
    try:
        client = build_client()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    completions = LoggingCompletions(
        client.chat.completions, agent="picker", dialog_id=dialog_id
    )
    try:
        picks = pick_for_group(
            participants,
            as_client(completions),
            search=default_search(),
            dialog_id=dialog_id,
        )
    except (OpenAIError, ValueError) as exc:
        raise HTTPException(
            status_code=503, detail="Модель сейчас недоступна, попробуйте позже"
        ) from exc
    save_picks(round_id, picks)
    return MatchResponse(
        dialog_id=dialog_id, round_id=round_id, picks=picks, usage=completions.usage
    )
