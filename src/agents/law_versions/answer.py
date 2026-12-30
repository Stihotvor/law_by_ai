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
from agents.knowledge_graph.extraction import article_references
from core.law_versions.build import Status
from core.law_versions.search import InForce, LawHit
from core.llm.errors import LLMConfigError, LLMError

__all__ = ["LANGUAGES", "DatedAnswer", "Linked", "Step", "Unwritten", "answer_on_date"]

_log = logging.getLogger(__name__)

# Codes offered to the reader, with the name the model is given.
LANGUAGES = {"pl": "Polish", "en": "English", "uk": "Ukrainian"}
# Articles shown first; more would bury the reader.
MAX_HITS = 6
# Articles kept for "Show more": in the measurement the expected article was in the first 15
# for 34 of 36 questions, and in the first 6 for 30 (docs/design/show-more/design.md).
MAX_MORE_HITS = 15
# Wordings the model reads, and characters of each: the sizes of the measurement
# (docs/evals/hosted-llm.md).
MAX_SOURCES = 4
# Referenced articles the model also reads, after the found ones. Their effect is not measured.
MAX_LINKED_SOURCES = 2
# Steps along the references from a found article, and articles added that way in all.
MAX_HOPS = 2
MAX_LINKED = 6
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
    FOLLOWING = "following"
    WRITING = "writing"


class Unwritten(StrEnum):
    """Why there are quotes but no written text."""

    OFF = "off"
    ADVICE = "advice"
    UNCERTAIN = "uncertain"  # every wording found needs review
    FAILED = "failed"  # the model did not answer
    UNCITED = "uncited"  # its text did not cite the sources


@dataclass(frozen=True)
class Linked:
    """An article that another shown article refers to (``via``), as it read on the day."""

    wording: InForce
    via_law: str
    via_article: str


@dataclass(frozen=True)
class DatedAnswer:
    """``hits`` empty means nothing was found. ``[n]`` in ``text`` is ``sources[n - 1]``.

    ``more`` holds the next nearest articles. No reference of theirs is followed and no model
    reads them.
    """

    hits: tuple[LawHit, ...]
    linked: tuple[Linked, ...] = ()
    sources: tuple[LawHit | InForce, ...] = ()
    text: str | None = None
    unwritten: Unwritten | None = None
    more: tuple[LawHit, ...] = ()


class Search(Protocol):
    def search(self, query: str, on: date, *, limit: int = 10) -> list[LawHit]: ...

    def read(self, articles: list[tuple[str, str]], on: date) -> list[InForce]: ...


class Writer(Protocol):
    def chat(self, agent_name: str, messages: list[dict[str, str]]) -> str: ...


def _messages(
    question: str, on: date, language: str, sources: tuple[LawHit | InForce, ...]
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


def _follow(
    search: Search, hits: tuple[LawHit, ...], on: date, on_step: Callable[[Step], None]
) -> tuple[Linked, ...]:
    """Walk the references of the found articles, breadth first, up to the limits."""
    seen = {(h.law_key, h.version.article) for h in hits}
    frontier: list[LawHit | InForce] = list(hits)
    linked: list[Linked] = []
    for _ in range(MAX_HOPS):
        wanted: dict[tuple[str, str], tuple[str, str]] = {}
        for item in frontier:
            for ref in article_references(item.law_key, item.version.text or ""):
                if ref not in seen:
                    wanted.setdefault(ref, (item.law_key, item.version.article))
        if not wanted or len(linked) == MAX_LINKED:
            break
        on_step(Step.FOLLOWING)
        seen.update(wanted)
        found = {
            (row.law_key, row.version.article): row
            for row in search.read(list(wanted), on)
            if row.version.text is not None
        }
        new = [Linked(found[ref], *via) for ref, via in wanted.items() if ref in found]
        new = new[: MAX_LINKED - len(linked)]
        linked += new
        frontier = [item.wording for item in new]
    return tuple(linked)


def _trusted(found: list[LawHit], linked: tuple[Linked, ...]) -> list[InForce]:
    """Referred wordings the model may read: certain, and reached through certain ones only."""
    pending = {
        (x.wording.law_key, x.wording.version.article): x.wording
        for x in linked
        if x.wording.version.status != Status.REVIEW
    }
    queue: list[LawHit | InForce] = list(found)
    trusted: list[InForce] = []
    for source in queue:  # grows as wordings are reached, nearest first
        for ref in article_references(source.law_key, source.version.text or ""):
            if wording := pending.pop(ref, None):
                trusted.append(wording)
                queue.append(wording)
    return trusted


def answer_on_date(
    search: Search,
    writer: Writer | None,
    question: str,
    on: date,
    language: str,
    on_step: Callable[[Step], None] = lambda step: None,
) -> DatedAnswer:
    """Search, follow references, then write when *writer* is given.

    Errors of the search and of the reads pass through.
    """
    if language not in LANGUAGES:
        raise ValueError("unknown language")
    on_step(Step.SEARCHING)
    found_hits = tuple(search.search(question, on, limit=MAX_MORE_HITS))
    hits = found_hits[:MAX_HITS]
    if not hits:
        return DatedAnswer(hits)
    linked = _follow(search, hits, on, on_step)
    referred_to = {(x.wording.law_key, x.wording.version.article) for x in linked}
    more = tuple(
        h for h in found_hits[MAX_HITS:] if (h.law_key, h.version.article) not in referred_to
    )
    if writer is None:
        return DatedAnswer(hits, linked, unwritten=Unwritten.OFF, more=more)
    if is_advice_request(question):
        return DatedAnswer(hits, linked, unwritten=Unwritten.ADVICE, more=more)
    found = [h for h in hits if h.version.status != Status.REVIEW][:MAX_SOURCES]
    if not found:
        return DatedAnswer(hits, linked, unwritten=Unwritten.UNCERTAIN, more=more)
    referred = _trusted(found, linked)
    sources = (*found, *referred[:MAX_LINKED_SOURCES])
    on_step(Step.WRITING)
    try:
        text = writer.chat("legal_research", _messages(question, on, language, sources)).strip()
    except (LLMError, LLMConfigError) as error:
        _log.error("dated answer not written: %s", type(error).__name__)
        return DatedAnswer(hits, linked, unwritten=Unwritten.FAILED, more=more)
    if len(text) > MAX_TEXT_CHARS or not _cites(text, len(sources)):
        return DatedAnswer(hits, linked, unwritten=Unwritten.UNCITED, more=more)
    return DatedAnswer(hits, linked, sources, text, more=more)
