"""Answer a question with the law as it read on a given day (ADR-0020).

The quotes are the answer. A model may add a short text above them; it reads only the
quoted wordings, never one that needs review, and a text without a valid citation is dropped.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from enum import StrEnum
from typing import Protocol

from agents.bureaucracy_assistant.advice_guard import is_advice_request
from core.law_versions.build import Status
from core.law_versions.search import LawHit
from core.llm.errors import LLMConfigError, LLMError

__all__ = ["LANGUAGES", "DatedAnswer", "Step", "Unwritten", "answer_on_date"]

_log = logging.getLogger(__name__)

# Codes offered to the reader, with the name the model is given.
LANGUAGES = {"pl": "Polish", "en": "English", "uk": "Ukrainian"}
# Articles shown; more would bury the reader.
MAX_HITS = 6
# Wordings the model reads, and characters of each: the sizes of the measurement
# (docs/evals/hosted-llm.md).
MAX_SOURCES = 4
MAX_SOURCE_CHARS = 3000
# Longest written text kept; the prompt asks for three sentences.
MAX_TEXT_CHARS = 2000

_PROMPT = (
    "You answer questions about Polish law. Use only the sources. Answer in at most three "
    "sentences and cite each source you use as [1], [2]. If the sources do not answer the "
    "question, say that and cite the sources you read. Do not give advice."
)
_CITATION = re.compile(r"\[(\d+(?:\s*,\s*\d+)*)\]")


class Step(StrEnum):
    SEARCHING = "searching"
    WRITING = "writing"


class Unwritten(StrEnum):
    """Why there are quotes but no written text."""

    OFF = "off"
    ADVICE = "advice"
    UNCERTAIN = "uncertain"  # every wording found needs review
    FAILED = "failed"  # the model did not answer
    UNCITED = "uncited"  # its text did not cite the sources


@dataclass(frozen=True)
class DatedAnswer:
    """``hits`` empty means nothing was found. ``[n]`` in ``text`` is ``sources[n - 1]``."""

    hits: tuple[LawHit, ...]
    sources: tuple[LawHit, ...] = ()
    text: str | None = None
    unwritten: Unwritten | None = None


class Search(Protocol):
    def search(self, query: str, on: date, *, limit: int = 10) -> list[LawHit]: ...


class Writer(Protocol):
    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str: ...


def _messages(
    question: str, on: date, language: str, sources: tuple[LawHit, ...]
) -> list[dict[str, str]]:
    quoted = "\n\n".join(
        f"[{n}] Art. {hit.version.article} of {hit.law_key}, wording in force on {on}:\n"
        f"{(hit.version.text or '')[:MAX_SOURCE_CHARS]}"
        for n, hit in enumerate(sources, start=1)
    )
    return [
        {"role": "system", "content": _PROMPT},
        {
            "role": "user",
            "content": f"Sources:\n{quoted}\n\nDate of the case: {on}\nQuestion: {question}\n\n"
            f"Write the answer in {LANGUAGES[language]}.",
        },
    ]


def _cites(text: str, count: int) -> bool:
    numbers = [int(n) for group in _CITATION.findall(text) for n in group.split(",")]
    return bool(numbers) and all(1 <= n <= count for n in numbers)


def answer_on_date(
    search: Search,
    writer: Writer | None,
    question: str,
    on: date,
    language: str,
    on_step: Callable[[Step], None] = lambda step: None,
) -> DatedAnswer:
    """Search, then write when *writer* is given. Errors of the search pass through."""
    if language not in LANGUAGES:
        raise ValueError("unknown language")
    on_step(Step.SEARCHING)
    hits = tuple(search.search(question, on, limit=MAX_HITS))
    if not hits:
        return DatedAnswer(hits)
    if writer is None:
        return DatedAnswer(hits, unwritten=Unwritten.OFF)
    if is_advice_request(question):
        return DatedAnswer(hits, unwritten=Unwritten.ADVICE)
    sources = tuple(h for h in hits if h.version.status != Status.REVIEW)[:MAX_SOURCES]
    if not sources:
        return DatedAnswer(hits, unwritten=Unwritten.UNCERTAIN)
    on_step(Step.WRITING)
    try:
        text = writer.chat("legal_research", _messages(question, on, language, sources)).strip()
    except (LLMError, LLMConfigError) as error:
        _log.error("dated answer not written: %s", type(error).__name__)
        return DatedAnswer(hits, unwritten=Unwritten.FAILED)
    if len(text) > MAX_TEXT_CHARS or not _cites(text, len(sources)):
        return DatedAnswer(hits, unwritten=Unwritten.UNCITED)
    return DatedAnswer(hits, sources, text)
