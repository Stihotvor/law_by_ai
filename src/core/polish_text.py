"""Reduce Polish words to base forms (lemmas) with Morfeusz 2.

The only module that imports ``morfeusz2``. The index and the query both go
through it, so they split and reduce text the same way. A load error of the
analyser reaches the caller: unreduced text is never returned in its place.
"""

import logging
import re
import threading
import unicodedata
from collections.abc import Iterator
from functools import lru_cache

import morfeusz2

_log = logging.getLogger(__name__)

# Longer runs are not Polish words; this keeps junk out of the analyser and the cache.
MAX_WORD_LENGTH: int = 64
# Bounds the memory of the cache in a long-running process.
CACHE_SIZE: int = 20_000
# PostgreSQL limits a tsvector to 1 MB and `||` adds title and content, so both share this.
INDEX_BUDGET: int = 900_000
# Bytes a new term adds to a tsvector besides its text, and bytes a repeat adds.
TERM_OVERHEAD: int = 6
REPEAT_COST: int = 2
# PostgreSQL keeps at most 255 positions for one term.
MAX_TERM_REPEATS: int = 255
# Bounds the size of the search expression built from one query.
MAX_QUERY_GROUPS: int = 32
# Bounds the analysis work for one query; the group limit does not stop repeated words.
MAX_QUERY_CHARS: int = 1000

_WORD = re.compile(r"[^\W_]+")
_LEADING_DIGITS = re.compile(r"\d+")
_SOFT_HYPHEN = "\u00ad"

_create_lock = threading.Lock()
# The library does not state that it is thread safe.
_analyse_lock = threading.Lock()
_analyser: morfeusz2.Morfeusz | None = None


def words(text: str) -> Iterator[str]:
    """Return the words of *text*, as the index splits it."""
    # NFC is required: Morfeusz does not know decomposed (NFD) words.
    normalised = unicodedata.normalize("NFC", text.replace(_SOFT_HYPHEN, ""))
    return (match.group() for match in _WORD.finditer(normalised))


def _get_analyser() -> morfeusz2.Morfeusz:
    global _analyser
    with _create_lock:
        if _analyser is None:
            # The default case handling adds proper names for capitalised words only.
            _analyser = morfeusz2.Morfeusz(case_handling=morfeusz2.IGNORE_CASE)
        return _analyser


@lru_cache(maxsize=CACHE_SIZE)
def _cached_forms(word: str) -> tuple[str, ...]:
    analyser = _get_analyser()
    with _analyse_lock:
        segments = analyser.analyse(word)
    first = min(start for start, _, _ in segments)
    # Later start positions are agglutinated forms, such as "em" in "miałem".
    lemmas = (interp[1] for start, _, interp in segments if start == first)
    return tuple(dict.fromkeys(lemma.split(":", 1)[0].lower() for lemma in lemmas))


def base_forms(word: str) -> tuple[str, ...]:
    """Return every base form of a word, or the word itself if it is unknown.

    A word with a digit is an identifier, such as "2024b". The analyser would cut
    its letters off, so it stays whole.
    """
    if len(word) > MAX_WORD_LENGTH or any(char.isdigit() for char in word):
        return (word.lower(),)
    return _cached_forms(word)


def is_known(word: str) -> bool:
    """Return whether the analyser knows *word* as a Polish word (or name or acronym)."""
    if len(word) > MAX_WORD_LENGTH:
        return False
    analyser = _get_analyser()
    with _analyse_lock:
        return any(interp[2] != "ign" for _, _, interp in analyser.analyse(word))


def _indexed_forms(word: str) -> tuple[str, ...]:
    """Base forms, plus the number of a word such as "2024r" so "2024" finds it."""
    forms = base_forms(word)
    number = _LEADING_DIGITS.match(word)
    if number is None or number.group() == word:
        return forms
    return (*forms, number.group())


class _Budget:
    """The byte budget and repeat counts that both index strings share."""

    def __init__(self) -> None:
        self._left = INDEX_BUDGET
        self._counts: dict[str, int] = {}
        self.exhausted = False

    def terms(self, text: str) -> str:
        """Return the forms of the words in ``text`` that fit, space separated."""
        emitted: list[str] = []
        for word in words(text):
            if self.exhausted:
                break
            emitted.extend(self._take(_indexed_forms(word)))
        return " ".join(emitted)

    def _take(self, forms: tuple[str, ...]) -> list[str]:
        allowed = [form for form in forms if self._counts.get(form, 0) < MAX_TERM_REPEATS]
        cost = sum(
            REPEAT_COST if form in self._counts else len(form.encode()) + TERM_OVERHEAD
            for form in allowed
        )
        if cost > self._left:
            self.exhausted = True
            return []
        self._left -= cost
        for form in allowed:
            self._counts[form] = self._counts.get(form, 0) + 1
        return allowed


def index_terms(title: str, content: str) -> tuple[str, str]:
    """Return the title and content strings to index, within one shared budget."""
    budget = _Budget()
    title_terms = budget.terms(title)
    content_terms = budget.terms(content)
    if budget.exhausted:
        _log.warning("search index budget used up; further words of a document are not indexed")
    return title_terms, content_terms


def word_forms(text: str) -> set[str]:
    """Return the base forms of all words of *text*, as the index holds them."""
    return {form for word in words(text) for form in _indexed_forms(word)}


def query_groups(query: str) -> list[tuple[str, ...]]:
    """Return one group of base forms for each distinct word of the query."""
    distinct: dict[str, str] = {}
    for word in words(query[:MAX_QUERY_CHARS]):
        distinct.setdefault(word.lower(), word)
        if len(distinct) == MAX_QUERY_GROUPS:
            break
    return [base_forms(word) for word in distinct.values()]
