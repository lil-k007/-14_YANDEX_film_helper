"""Чат в терминале. Пустая строка завершает диалог."""

from app.agent import run_agent_turn
from app.config import build_client
from app.llm import LoggingCompletions
from app.parser import as_client


def main():
    completions = LoggingCompletions(
        build_client().chat.completions, agent="film_agent", dialog_id="cli"
    )
    client = as_client(completions)
    history = None
    while True:
        try:
            text = input("Вы: ").strip()
            if not text:
                break
            result = run_agent_turn(text, client, history=history)
            history = result["messages"]
            print("Помощник:", result["final_text"])
        except (KeyboardInterrupt, EOFError):
            break
        except Exception as exc:
            print(f"Запрос не завершён: {type(exc).__name__}")
    print("Токены за сессию:", completions.usage)


if __name__ == "__main__":
    main()
