# Film Helper

Как часто вы с друзьями листаете каталог и никак не можете выбрать фильм?

**Film Helper** помогает компании подобрать фильм по пожеланиям участников. Сервис предлагает варианты, объясняет выбор и собирает оценки в общий рейтинг.

## Запуск

Нужен Python 3.11+.

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
```

Заполните в `.env` ключ, адрес и название модели, затем:

```bash
uvicorn app.main:app --reload
```

Проверить запросы можно на http://127.0.0.1:8000/docs. Журнал: `logs/events.jsonl`.

## Документы

- [Контракт API](docs/api_contract.md)
