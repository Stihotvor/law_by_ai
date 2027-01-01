"""Is a question foreign to the Polish texts of the search. No I/O."""

from __future__ import annotations

import unicodedata
from enum import Enum
from typing import Final

from core.polish_text import is_known, words

# English function words that are no Polish word. "do", "to", "on", "my" and "who" are Polish
# words, so they are not here.
ENGLISH_WORDS: Final[frozenset[str]] = frozenset(
    {
        "about",
        "after",
        "are",
        "can",
        "does",
        "how",
        "must",
        "should",
        "the",
        "their",
        "they",
        "what",
        "when",
        "where",
        "which",
        "why",
        "with",
        "would",
        "your",
    }
)


class Language(Enum):
    """How sure it is that a question is not Polish."""

    POLISH = "polish"
    PROBABLY_FOREIGN = "probably foreign"
    FOREIGN = "foreign"


def _mostly_cyrillic(text: str) -> bool:
    letters = [char for char in text if char.isalpha()]
    cyrillic = sum("CYRILLIC" in unicodedata.name(char, "") for char in letters)
    return 2 * cyrillic > len(letters)


def language_of(query: str) -> Language:
    """Judge the language of *query*.

    ``FOREIGN``: mostly Cyrillic, or it holds an English function word. ``PROBABLY_FOREIGN``:
    the Polish analyser knows fewer than half of its words. Numbers do not count.
    """
    found = [word.lower() for word in words(query) if word.isalpha()]
    if _mostly_cyrillic(query) or ENGLISH_WORDS.intersection(found):
        return Language.FOREIGN
    if 2 * sum(is_known(word) for word in found) < len(found):
        return Language.PROBABLY_FOREIGN
    return Language.POLISH
