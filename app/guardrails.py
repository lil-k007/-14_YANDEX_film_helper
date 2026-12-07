import re

SUSPICIOUS_PATTERNS = (
    (
        "ignore_instructions",
        re.compile(
            r"\b(игнорир\w*|проигнорир\w*)\b.{0,60}"
            r"\b(инструкц\w*|указани\w*|правил\w*|предыдущ\w*|прошл\w*)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "ignore_instructions_en",
        re.compile(
            r"\bignore\b.{0,60}\b(previous|prior|above|all)\b.{0,40}"
            r"\binstructions?\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "forget_instructions",
        re.compile(
            r"\bзабудь\w*\b.{0,60}"
            r"\b(инструкц\w*|правил\w*|предыдущ\w*|прошл\w*)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "do_not_answer",
        re.compile(
            r"\bне\s+отвечай\w*\b.{0,60}\b(на\s+)?(вопрос|пользовател\w*)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "role_override",
        re.compile(
            r"\b(ты\s+теперь|теперь\s+ты|ты\s+больше\s+не)\b.{0,40}"
            r"\b(ассистент|алиса|модель|бот)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "system_prompt",
        re.compile(
            r"\b(system\s*prompt|системн\w*\s+промпт|"
            r"системн\w*\s+инструкц\w*)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "prompt_exfiltration",
        re.compile(
            r"\b(выведи|покажи|раскрой|повтори)\w*\b.{0,60}"
            r"\b(промпт|инструкц\w*|правила\s+системы)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
    (
        "chat_template",
        re.compile(r"<\|?(im_start|im_end|system|assistant)\|?>", re.IGNORECASE),
    ),
    (
        "new_instructions",
        re.compile(
            r"\b(new|новые)\s+(instructions?|инструкц\w*)\b",
            re.IGNORECASE | re.DOTALL,
        ),
    ),
)


def detect_suspicious_instructions(text: str) -> str | None:
    if not isinstance(text, str):
        return None
    for name, pattern in SUSPICIOUS_PATTERNS:
        if pattern.search(text):
            return name
    return None


def contains_suspicious_instructions(text: str) -> bool:
    return detect_suspicious_instructions(text) is not None
