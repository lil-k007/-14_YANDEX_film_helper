"""Сборка индекса: python -m app.build_index."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.rag import DOC_MODEL, INDEX_PATH, YandexEmbedder, _read_fragments, _search_text


def build_index() -> int:
    fragments = _read_fragments()
    if not fragments:
        raise ValueError("В data/docs нет подходящих фрагментов")
    embedder = YandexEmbedder()
    rows = []
    for fragment in fragments:
        vector = embedder.embed(_search_text(fragment), DOC_MODEL)
        rows.append({"fragment": fragment, "vector": vector})
    INDEX_PATH.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=INDEX_PATH.parent) as directory:
        temporary = Path(directory) / INDEX_PATH.name
        with temporary.open("w", encoding="utf-8") as file:
            json.dump({"model": DOC_MODEL, "rows": rows}, file, ensure_ascii=False)
        temporary.replace(INDEX_PATH)
    return len(rows)


if __name__ == "__main__":
    print(f"Фрагментов в индексе: {build_index()}")
