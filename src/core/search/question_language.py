"""Is a question foreign to the Polish texts of the search. No I/O."""

from __future__ import annotations

import re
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


# A quoted word is named, not used: it says nothing about the language of the question.
_QUOTED: Final = re.compile(r'"[^"]*"|„[^”"]*[”"]|“[^”]*”|«[^»]*»')


class Language(Enum):
    """How sure it is that a question is not Polish."""

    POLISH = "polish"
    PROBABLY_FOREIGN = "probably foreign"
    FOREIGN = "foreign"


def _half_cyrillic(found: list[str]) -> bool:
    """A Ukrainian question may name Polish terms, so half of the words are enough."""
    cyrillic = sum(any("CYRILLIC" in unicodedata.name(char, "") for char in word) for word in found)
    return cyrillic > 0 and 2 * cyrillic >= len(found)


def language_of(query: str) -> Language:
    """Judge the language of *query*.

    ``FOREIGN``: at least half of the words are Cyrillic, or it holds an English function word
    outside quotation marks. ``PROBABLY_FOREIGN``: the Polish analyser knows fewer than half of
    its words. Numbers do not count.
    """
    found = [word.lower() for word in words(query) if word.isalpha()]
    unquoted = {word.lower() for word in words(_QUOTED.sub(" ", query))}
    if _half_cyrillic(found) or ENGLISH_WORDS.intersection(unquoted):
        return Language.FOREIGN
    if 2 * sum(is_known(word) for word in found) < len(found):
        return Language.PROBABLY_FOREIGN
    return Language.POLISH
