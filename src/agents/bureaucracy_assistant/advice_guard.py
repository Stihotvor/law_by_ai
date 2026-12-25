"""Deterministic guard that flags requests for legal advice."""

import re

from agents.bureaucracy_assistant.text import fold

# Phrases are written in folded form (lower case, no diacritics).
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
)

_ADVICE_PATTERNS: tuple[re.Pattern[str], ...] = tuple(
    re.compile(rf"\b{re.escape(phrase)}\b") for phrase in _PHRASES
)


def is_advice_request(question: str) -> bool:
    """Return True when the question asks for legal advice, not information."""
    folded = " ".join(fold(question).split())
    return any(pattern.search(folded) for pattern in _ADVICE_PATTERNS)
