"""Default retriever: matches a question against the aliases of the procedures.

An alias matches when the question holds every one of its words, in any order and any
Polish inflection. Ukrainian has no analyser, so its aliases list each case form. The title
and the step text do not count: step text names the terms of other procedures ("municipal
office", "PESEL" in the tax steps), so a match on it picks the wrong procedure. A procedure
with no alias never matches.

An alias with "tax" and "return" that does not say "PIT" could also fit another tax, so it has
two more rules. Without "income" it needs "tax return" side by side in the question, and no
other tax in it. With "income" it does not match a question about company tax.
"""

# ruff: noqa: RUF001  # Cyrillic letters are meant

import re
import unicodedata

from agents.bureaucracy_assistant.text import fold
from agents.bureaucracy_assistant.types import Candidate
from core.polish_text import base_forms
from core.procedures import ProcedureService, ProcedureSummary

_TOKEN = re.compile(r"[^\W_]+")
# Score of n matched question words = n / (n + k): 0.0 with no alias, 0.67 for one word,
# 0.80 for two, below 1.0 always.
_SATURATION = 0.5
# A procedure whose matched words are only a part of another one's words ("PESEL" beside
# "PESEL or NIP") is the less specific reading. Halved, it stays below 0.5.
_LESS_SPECIFIC = 0.5

_ENGLISH_STOP = (
    "a an and are as at be by can do does for from get how i in is it my of on or "
    "the to what when where which who with you need want should"
)
_POLISH_STOP = (
    "jak co czy do dla i jest jestem mam moge musze na nie o od po sie to w we z za ze "
    "lub oraz gdzie kiedy ktory chce chcialbym potrzebuje trzeba"
)
# Only the words that Ukrainian aliases and questions join names with ("on", "or").
_UKRAINIAN_STOP = "на чи або"
_STOP_WORDS = frozenset(f"{_ENGLISH_STOP} {_POLISH_STOP} {_UKRAINIAN_STOP}".split())
_TAX_RETURN = re.compile(r"\btax[\s-]+return\b", re.IGNORECASE)
_VALUE_ADDED_TAX = re.compile(r"\bvalue[\s-]+added[\s-]+tax\b", re.IGNORECASE)
# English words are not stemmed, so each form is listed.
_COMPANY_TAX = "cit companies company corporate corporation"
_OTHER_TAX = (
    "donation donations estate excise gift gifts inheritance inheritances inherited "
    "inheriting pcc properties property vat"
)
_COMPANY_TAX_WORDS = frozenset(_COMPANY_TAX.split())
_OTHER_TAX_WORDS = frozenset(f"{_COMPANY_TAX} {_OTHER_TAX}".split())

# The folded spelling of one word and its folded base forms.
type _Forms = frozenset[str]


def _words(text: str) -> list[_Forms]:
    """Return the forms of each distinct word of `text`, without stop words."""
    # NFC first: a combining mark is not a word character and would split the word.
    tokens = _TOKEN.findall(unicodedata.normalize("NFC", text))
    distinct = {fold(token): token for token in tokens}
    return [
        frozenset({folded, *(fold(form) for form in base_forms(token))})
        for folded, token in distinct.items()
        if folded not in _STOP_WORDS
    ]


def _alias_match(question: list[_Forms], alias: str) -> set[int]:
    """Return the positions of the question words that `alias` uses; empty if no match."""
    used: set[int] = set()
    for wanted in _words(alias):
        position = next((i for i, forms in enumerate(question) if forms & wanted), None)
        if position is None:
            return set()
        used.add(position)
    return used


def _fits_another_tax(text: str, question: list[_Forms], alias: str) -> bool:
    """Return True when a "tax return" `alias` must not answer the question `text`."""
    named = {fold(token) for token in _TOKEN.findall(alias)}
    if not {"tax", "return"} <= named or "pit" in named:
        return False
    asked = frozenset[str]().union(*question)
    # A word that the alias holds names the tax of its procedure, not another one.
    if "income" in named:
        return bool(asked & _COMPANY_TAX_WORDS - named)
    if _VALUE_ADDED_TAX.search(text) and not named & {"value", "vat"}:
        return True
    return bool(asked & _OTHER_TAX_WORDS - named) or not _TAX_RETURN.search(text)


def _matched(text: str, question: list[_Forms], summary: ProcedureSummary) -> frozenset[int]:
    """Return the positions of all question words that the matching aliases use."""
    return frozenset(
        i
        for alias in summary.aliases
        if not _fits_another_tax(text, question, alias)
        for i in _alias_match(question, alias)
    )


def _score(count: int) -> float:
    return count / (count + _SATURATION)


def _scores(matches: list[frozenset[int]]) -> list[float]:
    """Score each match.

    Procedures that the question names independently ("a PESEL and a residence card") get
    the same score, the lowest of theirs: word counts cannot tell which one is meant.
    """
    rivals = [m for m in matches if m and not any(m < other for other in matches)]
    shared = min((_score(len(m)) for m in rivals), default=0.0)
    return [shared if m in rivals else _score(len(m)) * _LESS_SPECIFIC for m in matches]


class LexicalRetriever:
    """Scores every procedure by the question words that its aliases explain."""

    def __init__(self, service: ProcedureService) -> None:
        self._service = service

    def search(self, question: str, limit: int) -> list[Candidate]:
        """Return up to `limit` candidates, best score first, ties by slug."""
        words = _words(question)
        summaries = self._service.list_procedures()
        scores = _scores([_matched(question, words, summary) for summary in summaries])
        found = [
            Candidate(slug=s.slug, title=s.title, score=score, revision=s.revision)
            for s, score in zip(summaries, scores, strict=True)
        ]
        found.sort(key=lambda c: (-c.score, c.slug))
        return found[:limit]
