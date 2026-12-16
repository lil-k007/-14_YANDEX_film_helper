"""Сводка времени и расхода токенов по журналу без содержимого диалогов."""

import argparse
import json
from pathlib import Path

LOG_PATH = Path(__file__).resolve().parents[1] / "logs" / "events.jsonl"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dialog", help="Идентификатор диалога, по умолчанию последний")
    parser.add_argument("--input-rate", type=float, help="Цена миллиона входных токенов")
    parser.add_argument("--output-rate", type=float, help="Цена миллиона выходных токенов")
    args = parser.parse_args()
    if any(rate is not None and rate < 0 for rate in (args.input_rate, args.output_rate)):
        parser.error("Тарифы должны быть неотрицательными")
    if not LOG_PATH.exists():
        print("Журнал пока отсутствует.")
        return
    events = []
    for line in LOG_PATH.read_text(encoding="utf-8").splitlines():
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if isinstance(event, dict) and event.get("dialog_id"):
            events.append(event)
    dialog = args.dialog or next((e["dialog_id"] for e in reversed(events)
                                  if e.get("event") == "llm_call"), None)
    calls = [e for e in events if e["dialog_id"] == dialog and e.get("event") == "llm_call"]
    if not calls:
        print("Вызовы модели для диалога не найдены.")
        return
    incoming = sum(e.get("prompt_tokens") or 0 for e in calls)
    outgoing = sum(e.get("completion_tokens") or 0 for e in calls)
    match = next((e for e in reversed(events)
                  if e["dialog_id"] == dialog and e.get("event") == "match_completed"), None)
    if match:
        print(f"Последний подбор целиком: {match.get('seconds')} с")
    print("Расход ниже суммарный по диалогу.")
    print(f"Вызовов модели: {len(calls)}")
    print(f"Входных токенов: {incoming}; выходных: {outgoing}")
    print(f"Сумма времени вызовов: {sum(e.get('seconds') or 0 for e in calls):.2f} с")
    if any(e.get("prompt_tokens") is None or e.get("completion_tokens") is None for e in calls):
        print("Часть вызовов не сообщила расход токенов. Оценка неполная.")
    if args.input_rate is not None and args.output_rate is not None:
        cost = (incoming * args.input_rate + outgoing * args.output_rate) / 1_000_000
        print(f"Оценка стоимости вызовов модели: {cost:.6f}")


if __name__ == "__main__":
    main()
