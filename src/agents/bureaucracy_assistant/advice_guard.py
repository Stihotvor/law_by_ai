"""Deterministic guard that flags requests for legal advice."""

# ruff: noqa: RUF001  # Cyrillic letters are meant

import re

from agents.bureaucracy_assistant.text import fold

# Phrases are folded when compiled, so English and Polish ones are written without diacritics
# and Ukrainian ones as typed (folding turns й into и).
_PHRASES: tuple[str, ...] = (
    # English
    "should i sue",
    "should i appeal",
    "should i file a lawsuit",
    "can i win",
    "will i win",
    "is it legal to",
    "what are my chances",
    "do i have a case",
    "is it worth suing",
    # Polish
    "czy powinienem pozwac",
    "czy powinnam pozwac",
    "czy powinienem sie odwolac",
    "czy powinnam sie odwolac",
    "czy mam szanse",
    "czy wygram",
    "czy warto pozwac",
    "czy mam sprawe",
    # Ukrainian
    "чи варто подавати до суду",
    "чи варто подати до суду",
    "чи варто мені подавати до суду",
    "чи варто мені подати до суду",
    "чи подавати до суду",
    "чи подавати мені до суду",
    "чи потрібно подавати до суду",
    "чи повинен я подати до суду",
    "чи повинна я подати до суду",
    "чи варто подавати в суд",
    "чи варто подати в суд",
    "чи варто мені подати в суд",
    "чи варто позиватися",
    "чи варто мені позиватися",
    "чи варто судитися",
    "чи варто оскаржувати",
    "чи варто оскаржити",
    "чи варто мені оскаржувати",
    "чи варто мені оскаржити",
    "чи повинен я оскаржити",
    "чи повинна я оскаржити",
    "чи маю я шанси",
    "чи маю шанси",
    "чи є у мене шанси",
    "чи є в мене шанси",
    "які мої шанси",
    "які в мене шанси",
    "які у мене шанси",
    "чи виграю",
    "чи зможу я виграти",
    "чи можу я виграти",
    "чи законно",
    "чи слід оскаржити",
    "чи слід оскаржувати",
    "чи слід мені оскаржити",
    "чи слід мені оскаржувати",
    "чи треба оскаржити",
    "чи треба оскаржувати",
    "чи треба мені оскаржити",
    "чи треба мені оскаржувати",
    "чи варто подавати апеляцію",
    "чи варто подати апеляцію",
    "чи варто мені подавати апеляцію",
    "чи варто мені подати апеляцію",
    "чи є шанси",
    "які шанси",
    "чи легально",
    "чи це законно",
)

_ADVICE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(rf"\b{re.escape(fold(phrase))}\b") for phrase in _PHRASES
)


def is_advice_request(question: str) -> bool:
    """Return True when the question asks for legal advice, not information."""
    folded = " ".join(fold(question).split())
    return any(pattern.search(folded) for pattern in _ADVICE_PATTERNS)
