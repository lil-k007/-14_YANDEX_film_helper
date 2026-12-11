"""HTTP API приложения. Формат запросов описан в docs/api_contract.md."""

import re
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from openai import OpenAIError
from pydantic import BaseModel, Field, StrictInt

from app.agent import run_agent_turn
from app.availability import check_cards_availability
from app.config import build_client
from app.confirmations import create_action
from app.consensus import choose_top_cards
from app.films_data import FILMS
from app.guardrails import contains_suspicious_instructions
from app.llm import LoggingCompletions
from app.parser import as_client
from app.picker import (
    MAX_PARTICIPANTS,
    default_search,
    pick_for_group,
    save_picks,
    validate_participants,
)
from app.voting import create_round, submit_rating
from app.routes_memory import router as memory_router

app = FastAPI(title="Film Helper")

# История живёт в памяти процесса: после перезапуска диалоги начинаются заново
MAX_DIALOGS = 200
MAX_USER_TURNS = 10
dialogs: dict[str, list] = {}
MEMORY_REQUEST_RE = re.compile(
    r"^\s*запомни\s*:\s*(?P<name>[^—:]{1,40})\s*[—:]\s*(?P<text>.{1,500})\s*$",
    re.IGNORECASE | re.DOTALL,
)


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
    excluded_film_ids: list[str] = Field(default_factory=list, max_length=len(FILMS))


class Candidate(BaseModel):
    film_id: str
    title: str
    year: int
    reason: str
    sources: list[Source] = Field(default_factory=list)


class Pick(BaseModel):
    name: str
    wishes: str
    film_id: str | None
    title: str | None
    year: int | None
    reason: str
    sources: list[Source] = Field(default_factory=list)
    candidates: list[Candidate] = Field(default_factory=list)


class MatchResponse(BaseModel):
    dialog_id: str
    round_id: str
    picks: list[Pick]
    cards: list[dict] = Field(default_factory=list)
    usage: dict[str, int]
    excluded_film_ids: list[str] = Field(default_factory=list)


class RatingRequest(BaseModel):
    round_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    name: str = Field(min_length=1, max_length=40)
    film_id: str = Field(min_length=1, max_length=20)
    rating: StrictInt = Field(ge=1, le=4)


class RatingResponse(BaseModel):
    status: Literal["rating", "ranked", "empty"]
    ranked_cards: list[dict] = Field(default_factory=list)
    excluded_film_ids: list[str] = Field(default_factory=list)
    completed_ratings: int
    total_ratings: int


class ChatResponse(BaseModel):
    dialog_id: str
    answer: str
    sources: list[Source] = Field(default_factory=list)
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
    memory_request = MEMORY_REQUEST_RE.fullmatch(request.message)
    if memory_request:
        name = memory_request.group("name").strip()
        text = memory_request.group("text").strip()
        if not name or not text:
            return ChatResponse(
                dialog_id=dialog_id,
                answer="Формат записи: «Запомни: имя — предпочтение».",
                usage={"prompt_tokens": 0, "completion_tokens": 0},
            )
        if contains_suspicious_instructions(text):
            return ChatResponse(
                dialog_id=dialog_id,
                answer="В этой формулировке не буду сохранять запись в память.",
                usage={"prompt_tokens": 0, "completion_tokens": 0},
            )
        action = create_action(
            "save_memory",
            {"name": name, "text": text},
            f"Запомнить для {name}: {text}?",
        )
        return ChatResponse(
            dialog_id=dialog_id,
            answer="Сохранить это в память? Подтвердите или отклоните действие.",
            pending_action=action,
            usage={"prompt_tokens": 0, "completion_tokens": 0},
        )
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
    """Подборщик, Согласователь и проверка доступности для группы."""
    participants = [person.model_dump() for person in request.participants]
    try:
        validate_participants(participants)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    known_ids = {film["id"] for film in FILMS}
    if any(film_id not in known_ids for film_id in request.excluded_film_ids):
        raise HTTPException(status_code=422, detail="Неизвестный film_id в excluded_film_ids")
    dialog_id = request.dialog_id or uuid4().hex
    round_id = uuid4().hex
    try:
        client = build_client()
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    picker_completions = LoggingCompletions(
        client.chat.completions, agent="picker", dialog_id=dialog_id
    )
    try:
        picks = pick_for_group(
            participants,
            as_client(picker_completions),
            search=default_search(),
            dialog_id=dialog_id,
            excluded_film_ids=set(request.excluded_film_ids),
        )
    except (OpenAIError, ValueError, RuntimeError) as exc:
        raise HTTPException(
            status_code=503, detail="Подбор сейчас недоступен, попробуйте позже"
        ) from exc
    save_picks(round_id, picks)
    consensus_completions = LoggingCompletions(
        client.chat.completions, agent="consensus", dialog_id=dialog_id
    )
    cards = choose_top_cards(
        round_id,
        picks,
        as_client(consensus_completions),
        excluded_film_ids=set(request.excluded_film_ids),
        dialog_id=dialog_id,
    )
    cards = check_cards_availability(cards)
    create_round(
        round_id,
        [person["name"] for person in participants],
        cards,
        excluded_film_ids=request.excluded_film_ids,
    )
    return MatchResponse(
        dialog_id=dialog_id,
        round_id=round_id,
        picks=picks,
        cards=cards,
        usage={
            name: picker_completions.usage[name] + consensus_completions.usage[name]
            for name in picker_completions.usage
        },
        excluded_film_ids=request.excluded_film_ids,
    )


@app.post("/api/group/rate", response_model=RatingResponse)
def group_rate(request: RatingRequest) -> RatingResponse:
    """Сохраняет оценку фильма и возвращает ход/итог ранжирования."""
    try:
        return RatingResponse(**submit_rating(
            request.round_id,
            request.name,
            request.film_id,
            request.rating,
        ))
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        status_code = 409 if "уже оценил" in str(exc) else 422
        raise HTTPException(status_code=status_code, detail=str(exc)) from exc


app.include_router(memory_router)
app.mount(
    "/",
    StaticFiles(directory=Path(__file__).resolve().parent.parent / "frontend", html=True),
    name="frontend",
)
