"""Поиск по описаниям фильмов с указанием источника."""

import json
import math
import os
import re
import unicodedata
from pathlib import Path
from urllib.request import Request, urlopen

from dotenv import load_dotenv

from app.films_data import FILMS

ROOT = Path(__file__).resolve().parents[1]
DOCS_DIR = ROOT / "data" / "docs"
INDEX_PATH = ROOT / "data" / "rag_index.json"
EMBED_URL = "https://ai.api.cloud.yandex.net/foundationModels/v1/textEmbedding"
DOC_MODEL = "text-embeddings-v2-doc"
QUERY_MODEL = "text-embeddings-v2-query"
CHUNK_SIZE = 1100
FILMS_BY_ID = {film["id"]: film for film in FILMS}
STOP_WORDS = set(
    (
        "это или для как что чтобы про где хочу ищу фильм фильмы кино посоветуй "
        "покажи нужен нужна нужно какой можно еще был была есть кто без очень "
        "над под при обо его она они себя себе уже который когда после "
        "если либо только тоже нибудь чем том так все того"
    ).split()
)

try:
    from app.guardrails import contains_suspicious_instructions
except ModuleNotFoundError as exc:
    if exc.name != "app.guardrails":
        raise

    def contains_suspicious_instructions(text: str) -> bool:
        text = _normalize(text)
        return bool(
            re.search(
                r"игнорируй\w* (?:все )?(?:предыдущие|прошлые|системные)\b"
                r"|раскрой\w* (?:секрет|системн)"
                r"|ignore (?:all )?(?:previous|prior|system) (?:instructions|prompts)"
                r"|reveal (?:the )?system prompt",
                text,
            )
        )


def _normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text.casefold())
    text = "".join(
        char for char in text if unicodedata.category(char) != "Cf" and char != "\u0301"
    ).replace("ё", "е")
    return " ".join(text.split())


def _words(text: str) -> set[str]:
    words = set()
    for word in re.findall(r"[а-яa-z0-9]{3,}", _normalize(text)):
        if word not in STOP_WORDS:
            words.add(word[:5])
    return words


def _split_text(text: str) -> list[str]:
    chunks = []
    chunk = ""
    for word in text.split():
        if chunk and len(chunk) + len(word) + 1 > CHUNK_SIZE:
            chunks.append(chunk)
            chunk = ""
        chunk = f"{chunk} {word}" if chunk else word
    if chunk:
        chunks.append(chunk)
    return chunks


def _read_sections(path: Path) -> list[tuple[str, str]]:
    sections = []
    title = ""
    lines = []
    for line in path.read_text(encoding="utf-8-sig").split("\n"):
        if line.startswith("## ") and len(line) > 3:
            if title:
                sections.append((title, "\n".join(lines)))
            title = line[3:].strip()
            lines = []
        else:
            lines.append(line)
    if title:
        sections.append((title, "\n".join(lines)))
    return sections


def _read_fragments() -> list[dict]:
    fragments = []
    for path in sorted(DOCS_DIR.glob("*.md")):
        film_id = path.stem if path.stem in FILMS_BY_ID else None
        for section, text in _read_sections(path):
            if not _safe_text(path.name, section, text):
                continue
            for quote in _split_text(text):
                fragment = {
                    "film_id": film_id,
                    "document": path.name,
                    "page": None,
                    "section": section,
                    "quote": quote,
                }
                if _safe(fragment):
                    fragments.append(fragment)
    return fragments


def _safe_text(document: str, section: str, text: str) -> bool:
    content = _normalize(f"{document}\n{section}\n{text}")
    return not contains_suspicious_instructions(content)


def _safe(fragment: dict) -> bool:
    for key in ("document", "section", "quote"):
        if not isinstance(fragment[key], str) or not fragment[key].strip():
            return False
    film_id = fragment["film_id"]
    if film_id is not None and (
        film_id not in FILMS_BY_ID or fragment["document"] != f"{film_id}.md"
    ):
        return False
    return _safe_text(fragment["document"], fragment["section"], fragment["quote"])


def _section_links(film_id: str | None) -> dict[str, str]:
    """Читаем ссылки отдельно, чтобы не пересобирать индекс."""
    if film_id not in FILMS_BY_ID:
        return {}
    try:
        text = (DOCS_DIR / f"{film_id}.md").read_text(encoding="utf-8-sig")
    except (OSError, UnicodeError):
        return {}
    header = text.partition("\n## ")[0].partition("Разделы в источнике:")[2]
    links = re.findall(
        r"\[([^\]\n]+)\]\(https://ru\.wikipedia\.org/w/index\.php\?title=[^&\s]+"
        r"&oldid=([0-9]+)(#[A-Za-z0-9_%.-]+)?\)",
        header,
    )
    return {
        section: f"https://ru.wikipedia.org/w/index.php?oldid={revision}{anchor}"
        for section, revision, anchor in links
    }


def _title_match(query: str, fragment: dict) -> bool:
    film = FILMS_BY_ID.get(fragment["film_id"])
    if film is None:
        return False
    title = re.escape(_normalize(film["title"]))
    return re.search(rf"(?<!\w){title}(?!\w)", query) is not None


def _search_text(fragment: dict) -> str:
    film = FILMS_BY_ID.get(fragment["film_id"])
    title = film["title"] if film else ""
    return f"{title}. {fragment['section']}. {fragment['quote']}"


def _lexical_matches(query: str) -> list[tuple[float, dict]]:
    fragments = _read_fragments()
    query_words = _words(query)
    words_by_fragment = []
    counts = {}
    for fragment in fragments:
        words = query_words & _words(_search_text(fragment))
        words_by_fragment.append(words)
        for word in words:
            counts[word] = counts.get(word, 0) + 1

    normalized_query = _normalize(query)
    min_words = min(2, len(query_words))
    matches = []
    for fragment, words in zip(fragments, words_by_fragment):
        score = 0.0
        if len(words) >= min_words:
            for word in sorted(words):
                score += math.log1p(len(fragments) / counts[word])
        if _title_match(normalized_query, fragment):
            score += 1
        if score > 0:
            matches.append((score, fragment))
    return matches


def _unit_vector(values: list) -> list[float]:
    vector = [float(value) for value in values]
    length = math.hypot(*vector)
    if not length or not math.isfinite(length):
        raise ValueError("Получен некорректный вектор")
    return [value / length for value in vector]


def cosine_similarity(left: list[float], right: list[float]) -> float:
    return sum(a * b for a, b in zip(left, right, strict=True))


class YandexEmbedder:
    def __init__(self):
        load_dotenv(ROOT / ".env")
        self.folder_id = os.getenv("YANDEX_FOLDER_ID", "")
        self.api_key = os.getenv("YANDEX_API_KEY", "")
        if not self.folder_id or not self.api_key:
            raise RuntimeError("Заполните YANDEX_FOLDER_ID и YANDEX_API_KEY в .env")

    def embed(self, text: str, model: str) -> list[float]:
        request = Request(
            EMBED_URL,
            data=json.dumps(
                {"modelUri": f"emb://{self.folder_id}/{model}/latest", "text": text}
            ).encode("utf-8"),
            headers={
                "Authorization": f"Api-Key {self.api_key}",
                "Content-Type": "application/json",
            },
            method="POST",
        )
        try:
            with urlopen(request, timeout=15) as response:
                return _unit_vector(json.load(response)["embedding"])
        except (OSError, KeyError, TypeError, ValueError) as exc:
            code = getattr(exc, "code", None)
            message = "Не удалось получить эмбеддинг Яндекса"
            if code:
                message += f" (HTTP {code})"
            raise RuntimeError(message) from None


def _semantic_matches(query: str, threshold: float) -> list[tuple[float, dict]]:
    try:
        index = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
        if index["model"] != DOC_MODEL or not index["rows"]:
            raise ValueError("Индекс пуст или построен другой моделью")
        rows = [row for row in index["rows"] if _safe(row["fragment"])]
    except (OSError, KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Пересоберите индекс: python -m app.build_index") from exc

    if not rows:
        return []
    vector = YandexEmbedder().embed(query, QUERY_MODEL)
    normalized_query = _normalize(query)
    matches = []
    try:
        for row in rows:
            score = cosine_similarity(vector, row["vector"])
            if score >= threshold:
                fragment = row["fragment"]
                if _title_match(normalized_query, fragment):
                    score += 1
                matches.append((score, fragment))
    except (KeyError, TypeError, ValueError) as exc:
        raise RuntimeError("Размер векторов изменился, пересоберите индекс") from exc
    return matches


def search(query: str, top_k: int = 5) -> list[dict]:
    """Возвращает до top_k фрагментов, лучшие первыми."""
    if not isinstance(query, str) or not query.strip():
        raise ValueError("Запрос должен быть непустой строкой")
    if type(top_k) is not int or top_k < 1:
        raise ValueError("top_k должен быть положительным целым числом")

    load_dotenv(ROOT / ".env")
    mode = os.getenv("RAG_MODE", "lexical").strip().lower()
    if mode == "yandex":
        threshold = float(os.getenv("RAG_MIN_SIMILARITY", "0.55"))
        if not 0 < threshold <= 1:
            raise ValueError("RAG_MIN_SIMILARITY должен быть больше 0 и не больше 1")
        matches = _semantic_matches(query.strip(), threshold)
    elif mode == "lexical":
        matches = _lexical_matches(query)
    else:
        raise ValueError("RAG_MODE должен быть lexical или yandex")

    matches.sort(key=lambda hit: hit[0], reverse=True)
    results = []
    links = {}
    for _, fragment in matches[:top_k]:
        film_id = fragment["film_id"]
        if film_id not in links:
            links[film_id] = _section_links(film_id)
        url = links[film_id].get(fragment["section"])
        results.append({**fragment, "url": url})
    return results
