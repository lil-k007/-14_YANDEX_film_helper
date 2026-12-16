# /// script
# requires-python = ">=3.12"
# dependencies = ["mcp>=1.2.0,<2", "httpx>=0.27"]
# ///
"""MCP-сервер: где смотреть фильмы и сериалы в российских стримингах.

Данные: JustWatch (неофициальный GraphQL API), регион RU.
Инструменты:
  - where_to_watch(query): найти фильм/сериал и показать, где он доступен
  - popular_on(service): популярное сейчас на конкретном сервисе

Особенности API, выясненные опытным путём:
  - Кинопоиск = "kpk" (не "kpsk"), ivi в RU-провайдерах JustWatch отсутствует
  - searchTitles требует аргумент source, у popularTitles его нет
  - retailPrice требует аргумент language
"""

import re
import time
from html import unescape
from html.parser import HTMLParser

import httpx
from urllib.parse import quote
from mcp.server.fastmcp import FastMCP
from typing import Annotated, Literal
from pydantic import Field

API = "https://apis.justwatch.com/graphql"
COUNTRY = "RU"
LANGUAGE = "ru"
TIMEOUT = 25.0

# short_name JustWatch -> человекочитаемое название
SERVICES = {
    "kpk": "Кинопоиск",
    "okk": "Okko",
    "mre": "more.tv",
    "pre": "Premier",
    "ama": "Amediateka",
    "ivi": "ivi",
    "itu": "iTunes",
    "atp": "Apple TV+",
    "mbi": "MUBI",
    "tvg": "Tvigle",
    "nfx": "Netflix",
    "wink": "Wink",
    "start": "Start",
    "kion": "Кион",
}

# Целевые сервисы пользователя: только Okko, Кинопоиск и Амедиатека
TARGET_SERVICES = {"okk", "kpk", "ama"}

# алиасы для popular_on -> short_name
SERVICE_ALIASES = {
    "кинопоиск": "kpk", "kinopoisk": "kpk", "кп": "kpk", "kp": "kpk",
    "окко": "okk", "okko": "okk",
    "more": "mre", "more.tv": "mre", "moretv": "mre", "мортв": "mre",
    "premier": "pre", "премьер": "pre",
    "amediateka": "ama", "амедиатека": "ama",
    "ivi": "ivi", "иви": "ivi",
    "itunes": "itu", "айтаюнс": "itu",
    "apple tv": "atp", "appletv": "atp", "apple": "atp",
    "mubi": "mbi", "муби": "mbi",
    "tvigle": "tvg", "твигл": "tvg",
}

KIND_MAP = {"movie": ["MOVIE"], "tv": ["SHOW"], "any": ["MOVIE", "SHOW"]}

# порядок группировок в выдаче
GROUPS = [
    ("FLATRATE", "подписка"),
    ("FREE", "бесплатно"),
    ("RENT", "аренда"),
    ("BUY", "покупка"),
]

SEARCH_QUERY = """
query ($country: Country!, $first: Int!, $filter: TitleFilter!, $language: Language!, $source: String!) {
  searchTitles(country: $country, first: $first, filter: $filter, language: $language, source: $source) {
    totalCount
    edges {
      node {
        objectType
        content(country: $country, language: $language) {
          title
          originalTitle
          originalReleaseYear
          scoring { imdbScore }
        }
        offers(country: $country, platform: WEB) {
          monetizationType
          retailPrice(language: $language)
          currency
          standardWebURL
          package { shortName }
        }
      }
    }
  }
}
"""

POPULAR_QUERY = """
query ($country: Country!, $first: Int!, $filter: TitleFilter!, $language: Language!) {
  popularTitles(country: $country, first: $first, filter: $filter, language: $language) {
    edges {
      node {
        objectType
        content(country: $country, language: $language) {
          title
          originalTitle
          originalReleaseYear
          scoring { imdbScore }
        }
        offers(country: $country, platform: WEB) {
          monetizationType
          retailPrice(language: $language)
          currency
          standardWebURL
          package { shortName }
        }
      }
    }
  }
}
"""

INSTRUCTIONS = """MCP-сервер для проверки доступности фильмов и сериалов в стримингах РФ.

Целевые сервисы пользователя (строго эти три):
1. Okko
2. Кинопоиск
3. Амедиатека
Все остальные сервисы (Apple TV+, Premier, Tvigle, MUBI, Иви и др.) пользователя НЕ интересуют, полностью игнорируй их.

Обязательный регламент поиска фильма или сериала:
1. Вызови where_to_watch(query): оттуда берется статус по Okko.
2. Обязательно вызови check_kinopoisk(query): это первоисточник Кинопоиска. Агрегатор JustWatch по Кинопоиску часто ошибается, поэтому статус Кинопоиска всегда подтверждается через check_kinopoisk.
3. Обязательно вызови check_amediateka(query): первоисточник Амедиатеки.
4. Выдай пользователю компактную сводку строго по его трем сервисам:
   - Кинопоиск: [статус + ссылка]
   - Okko: [статус + ссылка]
   - Амедиатека: [статус + ссылка]"""

mcp = FastMCP("where-to-watch", instructions=INSTRUCTIONS)

# --- Живая проверка Амедиатеки (каталог из sitemap: поиск + страница тайтла) ---

AMED_SITEMAPS = [
    "https://www.amediateka.ru/sitemap-content.xml",
    "https://www.amediateka.ru/sitemap-seasons.xml",
]
AMED_TTL = 6 * 3600
_amed_cache = [0.0, []]  # [timestamp, [(kind, url), ...]]

Query = Annotated[str, Field(min_length=1)]
SearchLimit = Annotated[int, Field(ge=1, le=20)]
PopularLimit = Annotated[int, Field(ge=1, le=100)]


def clean_query(query: str) -> str:
    query = query.strip()
    if not query:
        raise ValueError("Название не должно быть пустым.")
    return query


def title_words(title: str) -> list[str]:
    return re.findall(r"[^\W_]+", unescape(title).casefold().replace("ё", "е"))


def title_match(query: str, title: str) -> int:
    """Точное совпадение выше совпадения целой фразы, части слов не совпадают."""
    q, t = title_words(query), title_words(title)
    if not q:
        return 0
    if q == t:
        return 2
    return int(any(t[i:i + len(q)] == q for i in range(len(t) - len(q) + 1)))

# транслит, совместимый со слагами Амедиатки (poymat-meri, goryachiy-kofe...)
AMED_TRANS = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "e", "ё": "e",
    "ж": "zh", "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m",
    "н": "n", "о": "o", "п": "p", "р": "r", "с": "s", "т": "t", "у": "u",
    "ф": "f", "х": "h", "ц": "ts", "ч": "ch", "ш": "sh", "щ": "shch",
    "ъ": "", "ы": "y", "ь": "", "э": "e", "ю": "yu", "я": "ya",
}


async def amed_catalog() -> list[tuple[str, str]]:
    """Каталог Амедиатки из sitemap-ов, с кэшем на 6 часов."""
    if _amed_cache[0] and time.time() - _amed_cache[0] < AMED_TTL:
        return _amed_cache[1]
    items: list[tuple[str, str]] = []
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": KP_UA}, follow_redirects=True) as client:
        for sm in AMED_SITEMAPS:
            resp = await client.get(sm)
            resp.raise_for_status()
            locations = re.findall(r"<loc>([^<]+)</loc>", resp.text)
            if not locations:
                raise RuntimeError(f"Амедиатека: sitemap не содержит адресов: {sm}")
            for loc in locations:
                m = re.search(r"/watch/([a-z]+)_\d+_([a-z0-9-]+)$", loc)
                if m:
                    items.append((m.group(1), loc))
    items = list(dict.fromkeys(items))
    if not items:
        raise RuntimeError("Амедиатека: в sitemap не удалось разобрать каталог.")
    _amed_cache[0], _amed_cache[1] = time.time(), items
    return items


def amed_candidates(query: str, items: list[tuple[str, str]], cap: int = 8) -> list[tuple[float, str, str]]:
    def words(text: str) -> list[str]:
        text = "".join(AMED_TRANS.get(c, c) for c in text.casefold().replace("ё", "е"))
        return title_words(text.replace("j", "y"))

    toks = words(query)
    if not toks:
        return []
    scored = []
    for kind, url in items:
        slug = url.rsplit("_", 1)[-1]
        slug = re.sub(r"^final", "", slug)
        tokens = words(slug)
        if any(tokens[i:i + len(toks)] == toks for i in range(len(tokens) - len(toks) + 1)):
            scored.append((len(toks) / len(tokens), kind, url))
    scored.sort(key=lambda entry: -entry[0])
    return scored[:cap]


async def amed_names(query: str) -> list[str]:
    """JustWatch переводит английское название, наличие проверяется на Амедиатеке."""
    data = await gql(SEARCH_QUERY, {
        "country": COUNTRY, "first": 20,
        "filter": {"searchQuery": query, "objectTypes": KIND_MAP["any"]},
        "language": LANGUAGE, "source": "ALL",
    })
    names = [query]
    for edge in data["searchTitles"]["edges"]:
        content = edge["node"]["content"]
        titles = [t for t in (content.get("title"), content.get("originalTitle")) if t]
        if any(title_match(query, t) == 2 for t in titles):
            names.extend(titles)
    return list(dict.fromkeys(names))


def amed_page_title(title: str) -> str:
    title = re.sub(r"^(?:Фильм|Сериал)\s+", "", title, flags=re.I)
    return re.split(r"\s*\(|\s+смотреть онлайн", title, maxsplit=1, flags=re.I)[0].strip()

# --- Живая проверка Кинопоиска (первоисточник, в отличие от JustWatch) ---

KP_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
         "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36")
KP_TITLE_URL = "https://www.kinopoisk.ru/{kind}/{id}/"

# Кнопки онлайн-кинотеатра: матчим только HTML-разметку (>текст<), не JSON-конфиги UI вида "buttonText":"Смотреть сериал", которые лежат на каждой странице
KP_WATCH_RE = re.compile(r">\s*Смотреть (фильм|сериал|по подписке)\s*<")
KP_PRICE_RE = re.compile(r">\s*Смотреть за(?:\s|<[^>]+>)*(\d[\d\s]*)", re.S)
KP_ID_RE = re.compile(r'data-id="(\d+)" data-type="(film|series)"')


async def kp_get(client: httpx.AsyncClient, url: str) -> str:
    """Первый запрос Кинопоиск 302-ит на SSO, но выставляет куку disable_server_sso_redirect, повторный запрос с куками отдаёт страницу."""
    resp = await client.get(url)
    if resp.status_code in (301, 302, 303):
        resp = await client.get(url)
    resp.raise_for_status()
    return resp.text


def kp_status(html: str) -> str:
    if "captcha" in html.lower():
        return "❓ Кинопоиск показал капчу"
    if KP_WATCH_RE.search(html):
        return "✅ доступен (по подписке)"
    m = KP_PRICE_RE.search(html)
    if m:
        price = re.sub(r"<[^>]+>|\s+", "", m.group(1))
        return f"ℹ️ доступен за {price}₽ (аренда/покупка)"
    if "Буду смотреть" in html:
        return "❌ в онлайн-кинотеатре недоступен"
    return "❓ не удалось разобрать страницу"


class TitleMetaParser(HTMLParser):
    def __init__(self):
        super().__init__()
        self.title = ""

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "meta" and attrs.get("property") == "og:title":
            self.title = attrs.get("content", "")


def kp_title(html: str) -> str:
    parser = TitleMetaParser()
    parser.feed(html)
    return parser.title


async def kp_search_ids(client: httpx.AsyncClient, query: str, cap: int = 8) -> list[tuple[str, str]]:
    resp = await client.get("https://www.kinopoisk.ru/index.php?kp_query=" + quote(query))
    if resp.status_code in (301, 302, 303):
        loc = resp.headers.get("location", "")
        m = re.search(r"/(film|series)/(\d+)", loc)
        if m:
            return [(m.group(2), m.group(1))]
        resp = await client.get("https://www.kinopoisk.ru/index.php?kp_query=" + quote(query))
    resp.raise_for_status()
    html = resp.text
    if "captcha" in html.lower():
        raise RuntimeError("Кинопоиск показал капчу при поиске.")
    # приоритет у блока «Скорее всего, вы ищете», остальное просто кандидаты
    ids = [(m.group(1), m.group(2)) for m in KP_ID_RE.finditer(html)]
    blocks = re.split(r'<div class="element ', html)
    priority = [KP_ID_RE.search(b).groups() for b in blocks
                if b.startswith("most_wanted") and KP_ID_RE.search(b)]
    seen, ordered = set(), priority + ids
    return [i for i in ordered if not (i in seen or seen.add(i))][:cap]


async def gql(query: str, variables: dict) -> dict:
    async with httpx.AsyncClient(timeout=TIMEOUT, headers={"User-Agent": "justwatch-mcp/0.1"}) as client:
        resp = await client.post(API, json={"query": query, "variables": variables})
        # JustWatch отдаёт GraphQL-ошибки с не-200 статусом, читаем тело всегда
        try:
            data = resp.json()
        except Exception:
            resp.raise_for_status()
            raise RuntimeError(f"HTTP {resp.status_code}, в ответе нет JSON")
    if data.get("errors"):
        raise RuntimeError("\n".join(e.get("message", "?") for e in data["errors"]))
    return data["data"]


def format_price(offer: dict) -> str:
    # retailPrice(language: "ru") приходит готовой строкой вида "99,00₽"
    price = offer.get("retailPrice")
    if not price:
        return ""
    return f" ({str(price).replace(',00', '')})"


def format_offers(offers: list[dict], allowed_services: set[str] | None = None) -> str:
    seen: set[tuple[str, str]] = set()
    parts = []
    allowed = TARGET_SERVICES if allowed_services is None else allowed_services
    filtered = [o for o in offers if o.get("package", {}).get("shortName") in allowed]
    for mtype, label in GROUPS:
        names = []
        for o in filtered:
            if o["monetizationType"] != mtype:
                continue
            short = o["package"]["shortName"]
            if (short, mtype) in seen:
                continue
            seen.add((short, mtype))
            name = SERVICES.get(short, short)
            url = o.get("standardWebURL")
            if url and not url.startswith("https://www.justwatch.com"):
                if "tv.apple.com" in url:  # отрезаем трекинг-параметры Apple
                    url = url.split("?")[0]
                name = f"[{name}]({url})"
            if mtype in ("RENT", "BUY"):
                name += format_price(o)
            names.append(name)
        if names:
            parts.append(f"{label}: " + ", ".join(names))
    return " · ".join(parts) if parts else "нигде нет"


def format_title(node: dict, with_offers: bool = True, allowed_services: set[str] | None = None) -> str:
    c = node["content"]
    title = c["title"]
    if c.get("originalTitle") and c["originalTitle"] != title:
        title += f" / {c['originalTitle']}"
    if c.get("originalReleaseYear"):
        title += f" ({c['originalReleaseYear']})"
    if node.get("objectType") == "SHOW":
        title += " [сериал]"
    score = (c.get("scoring") or {}).get("imdbScore")
    if score:
        title += f" (IMDb {score:g})"
    if with_offers:
        title += "\n    " + format_offers(node.get("offers") or [], allowed_services=allowed_services)
    return title


@mcp.tool()
async def where_to_watch(
    query: Query,
    kind: Literal["movie", "tv", "any"] = "any",
    limit: SearchLimit = 5,
) -> str:
    """Найти фильм или сериал по названию и показать доступность в РФ (целевые сервисы: Okko, Кинопоиск, Амедиатека).

    Шум остальных сервисов (Tvigle, MUBI, Apple TV+ и др.) отсекается.
    Внимание: статус Кинопоиска обязательно подтверждай через check_kinopoisk, а Амедиатеки через check_amediateka.
    """
    query = clean_query(query)
    data = await gql(
        SEARCH_QUERY,
        {
            "country": COUNTRY,
            "first": 20,
            "filter": {"searchQuery": query, "objectTypes": KIND_MAP[kind]},
            "language": LANGUAGE,
            "source": "ALL",
        },
    )
    result = data["searchTitles"]
    edges = result["edges"]
    if not edges:
        return f"По запросу «{query}» ничего не нашлось в JustWatch (регион RU)."

    # Сначала совпадение названия, затем подписка и рейтинг.
    def key(e: dict) -> tuple:
        offers = [o for o in (e["node"].get("offers") or [])
                  if o.get("package", {}).get("shortName") in TARGET_SERVICES]
        has_flat = any(o["monetizationType"] == "FLATRATE" for o in offers)
        score = ((e["node"]["content"].get("scoring") or {}).get("imdbScore") or 0)
        c = e["node"]["content"]
        relevance = max(title_match(query, t) for t in (c["title"], c.get("originalTitle") or ""))
        return (-relevance, not has_flat, -score)

    edges.sort(key=key)
    shown = edges[:limit]
    lines = [f"«{query}»: найдено {result['totalCount']}, показываю топ {len(shown)}"]
    for e in shown:
        lines.append("- " + format_title(e["node"]))

    offers = [o for e in shown for o in (e["node"].get("offers") or [])
              if o.get("package", {}).get("shortName") in TARGET_SERVICES]
    if any(o["package"]["shortName"] == "kpk" for o in offers):
        lines.append("⚠️ JustWatch указывает Кинопоиск, но данные часто устаревшие. Обязательно перепроверь через check_kinopoisk.")
    elif not any(o["monetizationType"] == "FLATRATE" for o in offers):
        lines.append("⚠️ По подписке у JustWatch не нашлось. Обязательно проверь check_kinopoisk и check_amediateka.")
    return "\n".join(lines)


@mcp.tool()
async def check_kinopoisk(query: Query, limit: SearchLimit = 3) -> str:
    """Живая проверка на kinopoisk.ru (первоисточник).

    Обязательно вызывай для подтверждения доступности на Кинопоиске, так как JustWatch по Кинопоиску часто ошибается.
    Статусы: доступен (подписка) / за N₽ / недоступен.
    """
    query = clean_query(query)
    headers = {"User-Agent": KP_UA, "Accept-Language": "ru-RU,ru;q=0.9"}
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=headers, follow_redirects=False) as client:
        ids = await kp_search_ids(client, query)
        if not ids:
            return f"Кинопоиск: по запросу «{query}» ничего не нашлось."
        lines = []
        for kp_id, kind in ids[:limit]:
            url = KP_TITLE_URL.format(kind=kind, id=kp_id)
            html = await kp_get(client, url)
            title = kp_title(html) or f"{kind}/{kp_id}"
            lines.append(f"- {title}: {kp_status(html)} (id {kp_id}) {url}")
    return "Кинопоиск (живая проверка):\n" + "\n".join(lines)


@mcp.tool()
async def check_amediateka(query: Query, limit: SearchLimit = 3) -> str:
    """Живая проверка каталога Амедиатеки (первоисточник).

    Обязательно вызывай для подтверждения доступности на Амедиатеке.
    """
    query = clean_query(query)
    items = await amed_catalog()
    names = [query]
    cap = max(8, limit)
    cands = amed_candidates(query, items, cap=cap)
    if not cands:
        names = await amed_names(query)
        candidates = {}
        for name in names:
            for score, kind, url in amed_candidates(name, items, cap=cap):
                if url not in candidates or score > candidates[url][0]:
                    candidates[url] = (score, kind, url)
        cands = sorted(candidates.values(), key=lambda item: -item[0])[:cap]
    if not cands:
        return f"По запросу «{query}» не найдено совпадений в каталоге Амедиатеки (всего тайтлов: {len(items)}). Поиск по названиям не доказывает отсутствие фильма."
    headers = {"User-Agent": KP_UA, "Accept-Language": "ru-RU,ru;q=0.9"}
    async with httpx.AsyncClient(timeout=TIMEOUT, headers=headers, follow_redirects=True) as client:
        lines = []
        verified = []
        for _, kind, url in cands:
            try:
                resp = await client.get(url)
                resp.raise_for_status()
                title = kp_title(resp.text)
                relevance = max(title_match(name, amed_page_title(title)) for name in names)
                if not relevance:
                    continue
                kind_ru = "сериал" if kind.startswith(("serial", "series", "season")) else "фильм"
                verified.append((relevance, f"- {title}: ✅ есть в Амедиатеке ({kind_ru}) {url}"))
            except httpx.HTTPError:
                lines.append(f"- {url}: ❓ страница не открылась, наличие не подтверждено")
        verified.sort(key=lambda item: -item[0])
        lines = [text for _, text in verified[:limit]] + lines[:max(0, limit - len(verified))]
        if not lines:
            lines.append("Совпадения названия на страницах не подтверждены.")
    return ("Амедиатека (живая проверка, каталог " + str(len(items)) + " тайтлов):\n"
            + "\n".join(lines)
            + "\n⚠️ «есть в каталоге» почти всегда значит по подписке, отдельные позиции могут быть за N₽.")


@mcp.tool()
async def popular_on(
    service: str,
    kind: Literal["movie", "tv", "any"] = "movie",
    limit: PopularLimit = 10,
) -> str:
    """Популярные сейчас фильмы или сериалы на конкретном сервисе (кинопоиск, okko, premier, more.tv, амедиатека...)."""
    short = SERVICE_ALIASES.get(service.strip().lower())
    if not short:
        known = ", ".join(sorted(set(SERVICE_ALIASES.values())))
        return f"Неизвестный сервис «{service}». Доступны (short_name): {known}."
    data = await gql(
        POPULAR_QUERY,
        {
            "country": COUNTRY,
            "first": 100,
            "filter": {"objectTypes": KIND_MAP[kind]},
            "language": LANGUAGE,
        },
    )
    picked = [
        e["node"]
        for e in data["popularTitles"]["edges"]
        if any(o["package"]["shortName"] == short for o in (e["node"].get("offers") or []))
    ][:limit]
    if not picked:
        return f"Среди 100 популярных сейчас не нашлось доступных на {SERVICES.get(short, short)}."
    lines = [f"Популярное на {SERVICES.get(short, short)} ({'фильмы' if kind == 'movie' else kind if kind != 'any' else 'фильмы и сериалы'}):"]
    allowed = TARGET_SERVICES | {short}
    for i, node in enumerate(picked, 1):
        lines.append(f"{i}. " + format_title(node, allowed_services=allowed))
    if short == "kpk":
        lines.append("⚠️ Данные JustWatch по Кинопоиску неполны, список может быть неполным.")
    return "\n".join(lines)


if __name__ == "__main__":
    mcp.run()
