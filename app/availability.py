"""Проверка доступности через готовый MCP и локальный MCP-fallback."""

from __future__ import annotations

import asyncio
import json
import os
import re
import sys
import threading
import unicodedata
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.request import urlopen

from app.availability_cache import lookup_cached, save_cached, unknown_availability
from app.guardrails import contains_suspicious_instructions
from app.logger import log_event

ROOT = Path(__file__).resolve().parents[1]
READY_SERVER = ROOT / "mcp_servers" / "where_to_watch" / "server.py"
TOOL_TIMEOUT = 18
ROUND_TIMEOUT = 100
MAX_PARALLEL_FILMS = 2
_round_lock = threading.Lock()
OKKO_URL_RE = re.compile(r"\[Okko\]\((https?://[^)]+)\)", re.IGNORECASE)
URL_RE = re.compile(r"https?://[^\s)]+")


def _normalize(text: str) -> str:
    text = text.casefold().replace("ё", "е").replace("й", "\ue000")
    text = unicodedata.normalize("NFKD", text)
    return "".join(char for char in text if not unicodedata.combining(char)).replace(
        "\ue000", "й"
    )


def _is_russian_network() -> bool | None:
    """Определяет страну выхода в сеть; None при сетевой ошибке."""
    try:
        with urlopen("https://www.cloudflare.com/cdn-cgi/trace", timeout=4) as response:
            lines = response.read(4096).decode("utf-8", errors="replace").splitlines()
        location = next(line[4:] for line in lines if line.startswith("loc="))
        return location == "RU"
    except Exception:
        return None


def _text(result: Any) -> str:
    if getattr(result, "isError", False):
        raise RuntimeError("MCP вернул ошибку инструмента")
    content = getattr(result, "content", [])
    text = "\n".join(item.text for item in content if getattr(item, "type", None) == "text")
    if not text or contains_suspicious_instructions(text):
        raise RuntimeError("Ответ MCP пустой или отклонён guardrails")
    return text


def _matching_block(text: str, title: str, year: int) -> str:
    lines = text.splitlines()
    target = _normalize(title)
    for index, line in enumerate(lines):
        normalized = _normalize(line)
        if line.startswith("- ") and target and target in normalized and str(year) in line:
            block = [line]
            for following in lines[index + 1 :]:
                if following.startswith("- "):
                    break
                block.append(following)
            return "\n".join(block)
    return ""


def _service_result(status: str, url: str | None = None) -> dict:
    return {"status": status, "url": url}


def _parse_justwatch(text: str, title: str, year: int) -> dict:
    block = _matching_block(text, title, year)
    if not block:
        return _service_result("unknown")
    match = OKKO_URL_RE.search(block)
    if match:
        return _service_result("available", match.group(1))
    return _service_result("unknown")


def _parse_kinopoisk(text: str, title: str, year: int) -> dict:
    block = _matching_block(text, title, year)
    if not block:
        return _service_result("unknown")
    urls = URL_RE.findall(block)
    url = next((item.rstrip(".,") for item in urls if "kinopoisk.ru" in item), None)
    normalized = _normalize(block)
    if "доступен (по подписке)" in normalized or "доступен за" in normalized:
        return _service_result("available", url)
    if "в онлайн-кинотеатре недоступен" in normalized:
        return _service_result("unavailable", url)
    return _service_result("unknown")


def _parse_amediateka(text: str, title: str, year: int) -> dict:
    block = _matching_block(text, title, year)
    if not block or "есть в амедиатеке" not in _normalize(block):
        return _service_result("unknown")
    urls = URL_RE.findall(block)
    url = next((item.rstrip(".,") for item in urls if "amediateka.ru" in item), None)
    return _service_result("available", url)


def _combine(title: str, year: int, reports: dict[str, str | None]) -> dict:
    parsers = {
        "Okko": ("where_to_watch", _parse_justwatch),
        "Кинопоиск": ("check_kinopoisk", _parse_kinopoisk),
        "Амедиатека": ("check_amediateka", _parse_amediateka),
    }
    services = []
    for name, (tool, parser) in parsers.items():
        text = reports.get(tool)
        entry = parser(text, title, year) if text else _service_result("unknown")
        services.append({"name": name, **entry})
    statuses = [service["status"] for service in services]
    if "available" in statuses:
        overall = "available"
    elif all(status == "unavailable" for status in statuses):
        overall = "unavailable"
    else:
        overall = "unknown"
    return {
        "status": overall,
        "services": services,
        "checked_at": datetime.now(timezone.utc).isoformat(),
    }


async def _call_tool(session: Any, name: str, arguments: dict) -> str:
    result = await asyncio.wait_for(
        session.call_tool(name, arguments), timeout=TOOL_TIMEOUT
    )
    return _text(result)


async def _check_ready(cards: list[dict]) -> list[dict]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    command = os.getenv("WATCH_MCP_COMMAND") or sys.executable
    raw_args = os.getenv("WATCH_MCP_ARGS_JSON")
    args = json.loads(raw_args) if raw_args else [str(READY_SERVER)]
    params = StdioServerParameters(command=command, args=args)
    async with asyncio.timeout(ROUND_TIMEOUT):
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await asyncio.wait_for(session.initialize(), timeout=12)
                tool_list = await asyncio.wait_for(session.list_tools(), timeout=8)
                available_tools = {tool.name for tool in tool_list.tools}
                required_tools = {
                    "where_to_watch",
                    "check_kinopoisk",
                    "check_amediateka",
                }
                if not required_tools <= available_tools:
                    raise RuntimeError("В MCP не хватает инструментов проверки доступности")
                semaphore = asyncio.Semaphore(MAX_PARALLEL_FILMS)

                async def one(card: dict) -> dict:
                    async with semaphore:
                        query = f"{card['title']} {card['year']}"
                        reports = {}
                        for tool, arguments in (
                            ("where_to_watch", {"query": query, "kind": "movie", "limit": 5}),
                            ("check_kinopoisk", {"query": query, "limit": 3}),
                            ("check_amediateka", {"query": query, "limit": 3}),
                        ):
                            try:
                                reports[tool] = await _call_tool(session, tool, arguments)
                            except Exception:
                                reports[tool] = None
                        updated = dict(card)
                        updated["availability"] = _combine(
                            card["title"], card["year"], reports
                        )
                        return updated

                return await asyncio.gather(*(one(card) for card in cards))


async def _check_fallback(cards: list[dict]) -> list[dict]:
    from mcp import ClientSession, StdioServerParameters
    from mcp.client.stdio import stdio_client

    params = StdioServerParameters(
        command=sys.executable,
        args=["-m", "app.fallback_mcp_server"],
    )
    try:
        async with asyncio.timeout(15):
            async with stdio_client(params) as (read, write):
                async with ClientSession(read, write) as session:
                    await session.initialize()
                    tool_list = await session.list_tools()
                    if "lookup_availability" not in {tool.name for tool in tool_list.tools}:
                        raise RuntimeError("В локальном fallback нет lookup_availability")
                    updated = []
                    for card in cards:
                        result = await session.call_tool(
                            "lookup_availability", {"film_id": card["film_id"]}
                        )
                        data = json.loads(_text(result))
                        item = dict(card)
                        item["availability"] = data
                        updated.append(item)
                    return updated
    except Exception:
        return [dict(card, availability=lookup_cached(card["film_id"])) for card in cards]


def check_cards_availability(cards: list[dict]) -> list[dict]:
    """Проверяет готовым MCP; при сбое использует собственный локальный MCP."""
    if not cards:
        return cards
    if os.getenv("WATCH_MCP_ENABLED", "1").strip().lower() in {"0", "false", "no"}:
        return [dict(card, availability=lookup_cached(card["film_id"])) for card in cards]
    with _round_lock:
        country = _is_russian_network()
        if country is not True:
            log_event(
                "availability_skipped",
                reason="network_country_unknown" if country is None else "outside_ru",
            )
            return [dict(card, availability=unknown_availability()) for card in cards]
        try:
            checked = asyncio.run(_check_ready(cards))
            for card in checked:
                if card["availability"]["status"] != "unknown":
                    save_cached(card["film_id"], card["availability"])
            log_event("availability_checked", cards=len(checked), provider="ready_mcp")
            return checked
        except Exception as exc:
            log_event("availability_fallback", error=type(exc).__name__)
            fallback = asyncio.run(_check_fallback(cards))
            log_event("availability_checked", cards=len(fallback), provider="local_fallback")
            return fallback
