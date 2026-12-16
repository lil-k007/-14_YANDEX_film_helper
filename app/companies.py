"""Локальное JSON-хранилище компаний и профилей участников."""

from __future__ import annotations

import json
import threading
from pathlib import Path
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
COMPANIES_PATH = ROOT / "data" / "companies.json"
MAX_COMPANY_NAME = 100
MAX_PARTICIPANT_NAME = 40
MAX_WISHES_LENGTH = 500
MAX_COMPANY_PARTICIPANTS = 8
_ID_PATTERN = __import__("re").compile(r"^[0-9a-f]{32}$")
_lock = threading.RLock()


class CompanyStoreError(RuntimeError):
    """Ошибка чтения или проверки файла компаний."""


def list_companies() -> list[dict]:
    """Возвращает компании и их участников."""
    with _lock:
        return _read_unlocked()


def create_company(name: str) -> dict:
    """Создаёт пустую компанию с уникальным идентификатором."""
    company = {
        "company_id": uuid4().hex,
        "name": _required_text(name, MAX_COMPANY_NAME, "Название компании"),
        "participants": [],
    }
    with _lock:
        companies = _read_unlocked()
        companies.append(company)
        _write_unlocked(companies)
    return company


def update_company(company_id: str, name: str) -> dict:
    """Переименовывает компанию."""
    value = _required_text(name, MAX_COMPANY_NAME, "Название компании")
    with _lock:
        companies = _read_unlocked()
        company = _find_company(companies, company_id)
        company["name"] = value
        _write_unlocked(companies)
        return company


def delete_company(company_id: str) -> dict:
    """Удаляет компанию вместе с её профилями."""
    with _lock:
        companies = _read_unlocked()
        company = _find_company(companies, company_id)
        companies.remove(company)
        _write_unlocked(companies)
        return company


def add_participant(company_id: str, name: str, wishes: str) -> dict:
    """Добавляет профиль участника в выбранную компанию."""
    participant = {
        "participant_id": uuid4().hex,
        "name": _required_text(name, MAX_PARTICIPANT_NAME, "Имя участника"),
        "wishes": _required_text(wishes, MAX_WISHES_LENGTH, "Пожелания"),
    }
    with _lock:
        companies = _read_unlocked()
        company = _find_company(companies, company_id)
        _ensure_unique_name(company, participant["name"])
        if len(company["participants"]) >= MAX_COMPANY_PARTICIPANTS:
            raise ValueError(f"В компании может быть не больше {MAX_COMPANY_PARTICIPANTS} участников")
        company["participants"].append(participant)
        _write_unlocked(companies)
    return participant


def update_participant(
    company_id: str, participant_id: str, name: str, wishes: str
) -> dict:
    """Изменяет имя и пожелания участника внутри одной компании."""
    participant_name = _required_text(name, MAX_PARTICIPANT_NAME, "Имя участника")
    participant_wishes = _required_text(wishes, MAX_WISHES_LENGTH, "Пожелания")
    with _lock:
        companies = _read_unlocked()
        company = _find_company(companies, company_id)
        participant = next(
            (
                item
                for item in company["participants"]
                if item["participant_id"] == participant_id
            ),
            None,
        )
        if participant is None:
            raise KeyError("Участник не найден")
        _ensure_unique_name(
            company, participant_name, exclude_id=participant_id
        )
        participant["name"] = participant_name
        participant["wishes"] = participant_wishes
        _write_unlocked(companies)
        return participant


def delete_participant(company_id: str, participant_id: str) -> dict:
    """Удаляет профиль участника только из выбранной компании."""
    with _lock:
        companies = _read_unlocked()
        company = _find_company(companies, company_id)
        participant = next(
            (
                item
                for item in company["participants"]
                if item["participant_id"] == participant_id
            ),
            None,
        )
        if participant is None:
            raise KeyError("Участник не найден")
        company["participants"].remove(participant)
        _write_unlocked(companies)
        return participant


def _required_text(value: str, limit: int, label: str) -> str:
    if not isinstance(value, str):
        raise ValueError(f"{label}: ожидается текст")
    normalized = value.strip()
    if not normalized:
        raise ValueError(f"{label}: поле не должно быть пустым")
    if len(normalized) > limit:
        raise ValueError(f"{label}: максимум {limit} символов")
    return normalized


def _find_company(companies: list[dict], company_id: str) -> dict:
    company = next(
        (item for item in companies if item["company_id"] == company_id), None
    )
    if company is None:
        raise KeyError("Компания не найдена")
    return company


def _ensure_unique_name(
    company: dict, name: str, *, exclude_id: str | None = None
) -> None:
    if any(
        person["participant_id"] != exclude_id
        and person["name"].casefold() == name.casefold()
        for person in company["participants"]
    ):
        raise ValueError("В компании уже есть участник с таким именем")


def _read_unlocked() -> list[dict]:
    try:
        raw = COMPANIES_PATH.read_text(encoding="utf-8")
    except FileNotFoundError:
        return []
    except OSError as exc:
        raise CompanyStoreError("Не удалось прочитать хранилище компаний") from exc
    except UnicodeError as exc:
        raise CompanyStoreError("Файл компаний имеет неверную кодировку") from exc

    try:
        companies = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CompanyStoreError("Файл компаний содержит некорректный JSON") from exc
    if not isinstance(companies, list):
        raise CompanyStoreError("Файл компаний должен содержать список")

    company_ids: set[str] = set()
    participant_ids: set[str] = set()
    for company in companies:
        if (
            not isinstance(company, dict)
            or set(company) != {"company_id", "name", "participants"}
            or not isinstance(company["company_id"], str)
            or not _ID_PATTERN.fullmatch(company["company_id"])
            or company["company_id"] in company_ids
            or not isinstance(company["name"], str)
            or not company["name"].strip()
            or len(company["name"].strip()) > MAX_COMPANY_NAME
            or not isinstance(company["participants"], list)
            or len(company["participants"]) > MAX_COMPANY_PARTICIPANTS
        ):
            raise CompanyStoreError("Запись компании имеет неверный формат")
        company_ids.add(company["company_id"])
        names: set[str] = set()
        for participant in company["participants"]:
            if (
                not isinstance(participant, dict)
                or set(participant) != {"participant_id", "name", "wishes"}
                or not isinstance(participant["participant_id"], str)
                or not _ID_PATTERN.fullmatch(participant["participant_id"])
                or participant["participant_id"] in participant_ids
                or not isinstance(participant["name"], str)
                or not participant["name"].strip()
                or len(participant["name"].strip()) > MAX_PARTICIPANT_NAME
                or not isinstance(participant["wishes"], str)
                or not participant["wishes"].strip()
                or len(participant["wishes"].strip()) > MAX_WISHES_LENGTH
                or participant["name"].strip().casefold() in names
            ):
                raise CompanyStoreError("Запись участника имеет неверный формат")
            participant_ids.add(participant["participant_id"])
            names.add(participant["name"].strip().casefold())
    return companies


def _write_unlocked(companies: list[dict]) -> None:
    temporary = COMPANIES_PATH.with_suffix(".tmp")
    try:
        COMPANIES_PATH.parent.mkdir(parents=True, exist_ok=True)
        temporary.write_text(
            json.dumps(companies, ensure_ascii=False, indent=2), encoding="utf-8"
        )
        temporary.replace(COMPANIES_PATH)
    except OSError as exc:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise CompanyStoreError("Не удалось сохранить хранилище компаний") from exc
