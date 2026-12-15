# Film Helper

Веб-приложение с ИИ-агентами, которое помогает выбрать фильм. Проект в разработке.
Структура и приёмы взяты из учебного проекта «Алиса».

Сейчас готовы: агент с инструментом `search_films`, история диалога, API чата, журнал
вызовов модели и инструментов с расходом токенов, память, подтверждения, защита от
подозрительных инструкций и веб-интерфейс.

## Запуск

Нужен Python 3.11+. Можно взять окружение `alisa-course`:

```sh
conda activate alisa-course
python -m pip install -r requirements.txt
cp .env.example .env
```

Заполните в `.env` `YANDEX_API_KEY` и `YANDEX_FOLDER_ID`. Модель: Qwen 3.6 35B в Yandex AI Studio.

```sh
python -m app.hello_api            # проверка доступа к модели
python -m app.chat_demo            # чат в терминале
uvicorn app.main:app --reload      # API, проверка на http://127.0.0.1:8000/docs
python -m pytest -v                # тесты без сети
```

## Как устроено

| Файл | Что делает |
|---|---|
| `app/config.py` | Настройки и клиент AI Studio |
| `app/agent.py` | Цикл агента, не больше 5 шагов |
| `app/tools.py` | Описание и выполнение `search_films` |
| `app/search.py`, `app/ranking.py` | Фильтрация и сортировка в коде |
| `app/films_data.py` | Учебный каталог, 22 фильма |
| `app/parser.py` | Проверка ответа модели |
| `app/llm.py`, `app/logger.py` | Учёт токенов и журнал `logs/events.jsonl` |
| `app/main.py` | HTTP API и история диалогов |
| `app/routes_memory.py` | Маршруты памяти и подтверждений |
| `app/memory.py` | Память о вкусах в `data/memory.json` |
| `app/confirmations.py` | Подтверждения действий |
| `app/guardrails.py` | Проверка подозрительных инструкций |

## Ограничения

- Каталог маленький, длительность фильмов примерная, рейтингов нет.
- История диалогов хранится в памяти и пропадает после перезапуска.

## Документы

- [Контракт API](docs/api_contract.md)
- [Атаки и guardrails](docs/attacks.md)
