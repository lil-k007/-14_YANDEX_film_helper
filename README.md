# Film Helper

Веб-приложение с ИИ-агентами, которое помогает выбрать фильм. Проект в разработке.

Сейчас готовы: API чата, один агент, журнал вызовов модели с расходом токенов.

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
