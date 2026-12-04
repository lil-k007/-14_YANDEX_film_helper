"""Проверка доступа к модели: один запрос без инструментов."""

from app.config import MODEL, build_client
from app.parser import checked_message, read_field


def hello(client):
    """Просит у модели короткий ответ."""
    response = client.chat.completions.create(
        model=MODEL,
        max_tokens=8192,
        messages=[
            {"role": "user", "content": "В одном предложении: как выбрать фильм?"}
        ],
    )
    return read_field(checked_message(response), "content")


if __name__ == "__main__":
    print(hello(build_client()))
