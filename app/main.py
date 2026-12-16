"""HTTP API приложения. Формат запросов описан в api_contract.md."""

import re
import threading
import time
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException
from fastapi.staticfiles import StaticFiles
from openai import OpenAIError
from pydantic import BaseModel, Field, StrictInt

from app.agent import run_agent_turn
from app.availability import check_cards_availability
from app.companies import (
    CompanyStoreError,
    add_participant as add_company_participant,
    create_company,
    delete_company,
    delete_participant as delete_company_participant,
    list_companies,
    update_company,
    update_participant,
)
from app.config import build_client
from app.confirmations import clear_pending_actions, create_action
from app.consensus import choose_top_cards, local_picks, build_cards, _explain_film
from app.films_data import FILMS
from app.guardrails import contains_suspicious_instructions
from app.llm import LoggingCompletions
from app.logger import log_event
from app.parser import as_client
from app.picker import (
    default_search,
    pick_for_group,
    save_picks,
    validate_participants,
)
from app.voting import create_round, delete_round, submit_rating
from app.routes_memory import router as memory_router

app = FastAPI(title="Film Helper")

# История живёт в памяти процесса: после перезапуска диалоги начинаются заново
MAX_DIALOGS = 200
MAX_USER_TURNS = 10
dialogs: dict[str, list] = {}
_session_lock = threading.RLock()
_session_versions: dict[str, int] = {}
_session_rounds: dict[str, set[str]] = {}
_closed_dialogs: set[str] = set()
MEMORY_REQUEST_RE = re.compile(
    r"^\s*запомни\s*:\s*(?P<name>[^—:]{1,40}?)\s*(?:\s-\s|[—–:])\s*(?P<text>.{1,500})\s*$",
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
    company_id: str = Field(pattern=r"^[0-9a-f]{32}$")
    dialog_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    excluded_film_ids: list[str] = Field(default_factory=list, max_length=len(FILMS))


class CompanyNameRequest(BaseModel):
    name: str = Field(min_length=1, max_length=100)


class SessionRequest(BaseModel):
    dialog_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")
    round_id: str | None = Field(default=None, pattern=r"^[0-9a-f]{32}$")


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


def _company_http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, KeyError):
        return HTTPException(status_code=404, detail=str(exc).strip("'"))
    if isinstance(exc, CompanyStoreError):
        return HTTPException(status_code=500, detail=str(exc))
    return HTTPException(status_code=422, detail=str(exc))


@app.get("/api/companies")
def get_companies() -> list[dict]:
    try:
        return list_companies()
    except CompanyStoreError as exc:
        raise _company_http_error(exc) from exc


@app.post("/api/companies", status_code=201)
def post_company(request: CompanyNameRequest) -> dict:
    try:
        return create_company(request.name)
    except (ValueError, KeyError, CompanyStoreError) as exc:
        raise _company_http_error(exc) from exc


@app.patch("/api/companies/{company_id}")
def patch_company(company_id: str, request: CompanyNameRequest) -> dict:
    try:
        return update_company(company_id, request.name)
    except (ValueError, KeyError, CompanyStoreError) as exc:
        raise _company_http_error(exc) from exc


@app.delete("/api/companies/{company_id}")
def delete_company_route(company_id: str) -> dict:
    try:
        return delete_company(company_id)
    except (ValueError, KeyError, CompanyStoreError) as exc:
        raise _company_http_error(exc) from exc


@app.post("/api/companies/{company_id}/participants", status_code=201)
def post_company_participant(company_id: str, participant: Participant) -> dict:
    try:
        return add_company_participant(
            company_id, participant.name, participant.wishes
        )
    except (ValueError, KeyError, CompanyStoreError) as exc:
        raise _company_http_error(exc) from exc


@app.patch("/api/companies/{company_id}/participants/{participant_id}")
def patch_company_participant(
    company_id: str, participant_id: str, participant: Participant
) -> dict:
    try:
        return update_participant(
            company_id, participant_id, participant.name, participant.wishes
        )
    except (ValueError, KeyError, CompanyStoreError) as exc:
        raise _company_http_error(exc) from exc


@app.delete("/api/companies/{company_id}/participants/{participant_id}")
def delete_company_participant_route(company_id: str, participant_id: str) -> dict:
    try:
        return delete_company_participant(company_id, participant_id)
    except (ValueError, KeyError, CompanyStoreError) as exc:
        raise _company_http_error(exc) from exc


@app.post("/api/session/new")
def new_session(request: SessionRequest) -> dict:
    """Очищает временные данные только переданной сессии."""
    old_dialog_id = request.dialog_id
    round_ids = {request.round_id} if request.round_id else set()
    if old_dialog_id:
        with _session_lock:
            _session_versions[old_dialog_id] = _session_versions.get(old_dialog_id, 0) + 1
            round_ids.update(_session_rounds.get(old_dialog_id, set()))
    try:
        for round_id in round_ids:
            delete_round(round_id)
        if old_dialog_id:
            clear_pending_actions(old_dialog_id)
            with _session_lock:
                dialogs.pop(old_dialog_id, None)
                _session_rounds.pop(old_dialog_id, None)
                _closed_dialogs.add(old_dialog_id)
    except (OSError, ValueError, RuntimeError, CompanyStoreError) as exc:
        raise HTTPException(
            status_code=500,
            detail="Не удалось очистить текущую сессию; повторите попытку",
        ) from exc
    return {"status": "new", "dialog_id": uuid4().hex}


@app.post("/api/chat")
def chat(request: ChatRequest) -> ChatResponse:
    """Принимает сообщение и возвращает ответ агента."""
    dialog_id = request.dialog_id or uuid4().hex
    with _session_lock:
        if dialog_id in _closed_dialogs:
            raise HTTPException(status_code=409, detail="Сессия уже завершена")
        session_version = _session_versions.get(dialog_id, 0)
    memory_request = MEMORY_REQUEST_RE.fullmatch(request.message)
    if memory_request:
        name = memory_request.group("name").strip()
        text = memory_request.group("text").strip()
        if not name or not text:
            return ChatResponse(
                dialog_id=dialog_id,
                answer="Формат записи: «Запомни: имя - инфо».",
                usage={"prompt_tokens": 0, "completion_tokens": 0},
            )
        if contains_suspicious_instructions(text):
            return ChatResponse(
                dialog_id=dialog_id,
                answer="В этой формулировке не буду сохранять запись в память.",
                usage={"prompt_tokens": 0, "completion_tokens": 0},
            )
        with _session_lock:
            if _session_versions.get(dialog_id, 0) != session_version or dialog_id in _closed_dialogs:
                raise HTTPException(status_code=409, detail="Сессия уже завершена")
            action = create_action(
                "save_memory",
                {"name": name, "text": text},
                f"Запомнить для {name}: {text}?",
                dialog_id=dialog_id,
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
        with _session_lock:
            if _session_versions.get(dialog_id, 0) != session_version or dialog_id in _closed_dialogs:
                raise HTTPException(status_code=409, detail="Сессия уже завершена")
            if dialog_id not in dialogs and len(dialogs) >= MAX_DIALOGS:
                dialogs.pop(next(iter(dialogs)))
            dialogs[dialog_id] = trim_history(result["messages"])
    return ChatResponse(
        dialog_id=dialog_id, answer=result["final_text"], usage=completions.usage
    )


@app.post("/api/group/match")
def group_match(request: MatchRequest) -> MatchResponse:
    """Подборщик, Согласователь и проверка доступности для группы."""
    started = time.monotonic()
    try:
        company = next(
            (item for item in list_companies() if item["company_id"] == request.company_id),
            None,
        )
    except CompanyStoreError as exc:
        raise _company_http_error(exc) from exc
    if company is None:
        raise HTTPException(status_code=404, detail="Компания не найдена")
    participants = [
        {"name": person["name"], "wishes": person["wishes"]}
        for person in company["participants"]
    ]
    try:
        validate_participants(participants)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    known_ids = {film["id"] for film in FILMS}
    if any(film_id not in known_ids for film_id in request.excluded_film_ids):
        raise HTTPException(status_code=422, detail="Неизвестный film_id в excluded_film_ids")
    if not known_ids.difference(request.excluded_film_ids):
        raise HTTPException(
            status_code=409,
            detail="В каталоге закончились новые фильмы. Начните новую сессию.",
        )
    dialog_id = request.dialog_id or uuid4().hex
    round_id = uuid4().hex
    with _session_lock:
        if dialog_id in _closed_dialogs:
            raise HTTPException(status_code=409, detail="Сессия уже завершена")
        session_version = _session_versions.get(dialog_id, 0)
        _session_rounds.setdefault(dialog_id, set()).add(round_id)
    excluded = set(request.excluded_film_ids)
    picker_completions = consensus_completions = None
    try:
        client = build_client()
        picker_completions = LoggingCompletions(
            client.chat.completions, agent="picker", dialog_id=dialog_id
        )
        picks = pick_for_group(
            participants, as_client(picker_completions), search=default_search(),
            dialog_id=dialog_id, excluded_film_ids=excluded,
        )
        consensus_completions = LoggingCompletions(
            client.chat.completions, agent="consensus", dialog_id=dialog_id
        )
        cards = choose_top_cards(
            round_id, picks, as_client(consensus_completions),
            excluded_film_ids=excluded, dialog_id=dialog_id,
        )
        if not cards:
            raise ValueError("Модель не вернула подходящих кандидатов")
    except (OpenAIError, ValueError, RuntimeError, OSError):
        picks = local_picks(participants, excluded)
        rows = [{"film_id": p["film_id"],
                 "candidate_ids": [c["film_id"] for c in p["candidates"]]} for p in picks]
        cards = build_cards(round_id, picks, excluded_film_ids=excluded, rows=rows)
    catalog = {film["id"]: film for film in FILMS}
    for pick in picks:
        for candidate in pick["candidates"]:
            film = catalog.get(candidate["film_id"])
            if film:
                candidate["reason"] = _explain_film(film, [pick])
        if pick["candidates"]:
            pick["reason"] = pick["candidates"][0]["reason"]
    cards = check_cards_availability(cards)
    with _session_lock:
        if _session_versions.get(dialog_id, 0) != session_version or dialog_id in _closed_dialogs:
            raise HTTPException(status_code=409, detail="Сессия уже завершена")
        save_picks(round_id, picks)
        create_round(
            round_id,
            [person["name"] for person in participants],
            cards,
            excluded_film_ids=request.excluded_film_ids,
            company_id=request.company_id,
        )
    log_event("match_completed", dialog_id=dialog_id, round_id=round_id,
              seconds=round(time.monotonic() - started, 2))
    return MatchResponse(
        dialog_id=dialog_id,
        round_id=round_id,
        picks=picks,
        cards=cards,
        usage={
            name: (picker_completions.usage[name] if picker_completions else 0) +
            (consensus_completions.usage[name] if consensus_completions else 0)
            for name in ("prompt_tokens", "completion_tokens")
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
