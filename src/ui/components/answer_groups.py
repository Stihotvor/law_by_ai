"""The law and document groups of the Ask page (design book, task 6).

Each group searches on its own: a failure shows one fixed text in its group and leaves the
others. Titles and texts can hold markup; folded labels are escaped because a label reads
Markdown. The log holds class names only, never the question.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, replace
from datetime import date
from typing import Protocol

import streamlit as st

from agents.law_versions.answer import DatedAnswer, answer_on_date
from core.citations import Answer, Citation, NoReliableAnswer
from core.documents import DocumentFilters
from core.law_names import short_name
from core.law_versions.search import InForce, LawHit
from core.notices import WEAK_MATCH_NOTICE
from core.search.cited_answers import CitedAnswer
from core.search.hybrid import FoundDocument
from data.models import DocumentStatus
from ui import search_service
from ui.components import auth
from ui.components.checklist import plain
from ui.components.document_hit import show_document_hit
from ui.components.law_card import (
    TRANSITIONAL,
    card_body,
    referred,
    scope_lines,
    status_mark,
)

_log = logging.getLogger(__name__)

LAW_TITLE = "What the law says"
DOCUMENTS_TITLE = "Documents"
_HITS = 10  # quotes of documents, as on the Search page
LAW_DOWN = "The law texts cannot be searched now. Try again later."
_NO_VERSIONS = "No law texts with dates are stored yet."
_BEFORE = "No loaded law has a wording for this date."
_NOTHING = "No article close to the question was found for that date."
_PAST = "The loaded law texts do not reach {}. They go up to:"
_OTHER_DAY = "Your case date is {}. The law below is shown as on {}."
_DOCS_DOWN = "The documents cannot be searched now. Try again later."
_PARTIAL = "One part of the search is not available now. Some results can be missing."
_NO_DOCUMENT = "No approved document answers this with enough confidence."
_APPROVED_ONLY = "Only approved documents are searched."


class _Coverage(Protocol):
    def laws(self, on: date) -> list[tuple[str, str]]:
        """``(law_key, title)`` of each law that has a wording on *on*."""
        ...


@dataclass(frozen=True)
class LawPart:
    """What was found in the law on one day. ``note`` is said instead of articles."""

    on: date
    answer: DatedAnswer | None = None
    laws: tuple[tuple[str, str], ...] = ()
    left_out: tuple[str, ...] = ()
    # ``(key, title, last day)`` of each loaded law when none reaches the case date.
    short: tuple[tuple[str, str, date], ...] = ()
    # ``(button label, day)`` offered instead; kept after a click, so the other day stays.
    offers: tuple[tuple[str, date], ...] = ()
    note: str = ""
    failed: bool = False

    @property
    def found(self) -> bool:
        return self.answer is not None and bool(self.answer.hits)


@dataclass(frozen=True)
class DocumentsPart:
    answer: CitedAnswer | None = None

    @property
    def failed(self) -> bool:
        return self.answer is None or bool(self.answer.found.unavailable)


def search_law(question: str, on: date) -> LawPart:
    """The articles as they read on *on*; no model writes a text."""
    try:
        store = auth.get_store().law_version_store()
        loaded = store.loaded()
        if not loaded:
            return LawPart(on, note=_NO_VERSIONS)
        laws = store.laws(on)
        if not laws:
            if on > max(until for _, _, until in loaded):
                return LawPart(on, short=tuple(loaded), offers=_offered(store, loaded))
            return LawPart(on, note=_BEFORE)
        search = search_service.get_law_search()
        answer = answer_on_date(search, None, question, on, "pl")
    except Exception as exc:
        _log.error("law search failed: %s", type(exc).__name__)
        return LawPart(on, failed=True)
    searched = {key for key, _ in laws}
    left_out = tuple(short_name(key, title) for key, title, _ in loaded if key not in searched)
    return LawPart(on, answer, tuple(laws), left_out)


def _offered(store: _Coverage, loaded: list[tuple[str, str, date]]) -> tuple[tuple[str, date], ...]:
    """The newest day a law reaches, and the day all of them reach."""
    untils = [until for _, _, until in loaded]
    newest, common = max(untils), min(untils)
    offers = [(f"Show the law on {newest}", newest)]
    if common != newest:
        # A law whose first text is later than that day is not covered: do not say "all".
        what = "all laws" if len(store.laws(common)) == len(loaded) else "the law"
        offers.append((f"Show {what} on {common}", common))
    return tuple(offers)


def search_documents(question: str) -> DocumentsPart:
    """Quotes of approved documents; nothing is saved here."""
    try:
        return DocumentsPart(search_service.get_answer_service().evaluate(question, limit=_HITS))
    except Exception as exc:
        _log.error("document search failed: %s", type(exc).__name__)
        return DocumentsPart()


def _folded(hit: LawHit | InForce, on: date, via: str = "") -> None:
    version = hit.version
    name = short_name(hit.law_key, version.law_title)
    mark = status_mark(version)
    label = f"Art. {version.article} · {name}" + (f" · {mark}" if mark else "")
    with st.expander(plain(label)):
        card_body(hit, on, via, prefix="ask:")


def _offer_buttons(offers: tuple[tuple[str, date], ...], shown: date) -> date | None:
    chosen = None
    for label, day in offers:
        if day != shown and st.button(label, key=f"ask_law_day:{day}"):
            chosen = day
    return chosen


def show_law(part: LawPart, case_date: date, more_key: str, problem: str = "") -> date | None:
    """Show the law group; return the day of a clicked offer."""
    st.subheader(LAW_TITLE, anchor=False)
    if part.failed:
        st.error(LAW_DOWN)
        return None
    if part.note:
        st.text(part.note)
        # Offers of an earlier run stay; a first question has none here.
        return _offer_buttons(part.offers, part.on)
    if part.short:
        st.text(_PAST.format(case_date))
        for key, title, until in part.short:
            st.text(f"{short_name(key, title)}: {until}")
    if part.on != case_date:
        st.warning(_OTHER_DAY.format(case_date, part.on))
    chosen = _offer_buttons(part.offers, part.on)
    if problem:  # of the last offer: beside the buttons, not below the articles
        st.error(problem)
    answer = part.answer
    if answer is None:
        return chosen
    for line in scope_lines(part.on, list(part.laws), list(part.left_out)):
        st.text(line)
    if not answer.hits:
        st.text(_NOTHING)
        return chosen
    st.caption(TRANSITIONAL)
    for hit in answer.hits:
        _folded(hit, part.on)
    if answer.more:
        if st.session_state.get(more_key):
            for hit in answer.more:
                _folded(hit, part.on)
        else:
            # A callback, so that the run after the click already shows the articles.
            st.button(
                f"Show more ({len(answer.more)})",
                on_click=lambda: st.session_state.update({more_key: True}),
            )
    if answer.linked:
        st.text("Articles they refer to")
    for item in answer.linked:
        _folded(item.wording, part.on, referred(item))
    return chosen


def _readable(citations: list[Citation], found: dict[str, FoundDocument]) -> list[Citation]:
    """The quotes whose document the reader may still see, unchanged since the search."""
    ids = [c.document_id for c in citations if c.document_id]
    approved = DocumentFilters(status=DocumentStatus.APPROVED.value)
    now = auth.get_store().search_reader().documents(ids, approved)
    return [
        c
        for c in citations
        if c.document_id in now
        and now[c.document_id].last_updated == found[c.document_id].last_updated
    ]


def _checked(cited: CitedAnswer, citations: list[Citation]) -> DocumentsPart:
    """The part with only *citations*; a refusal when an answer lost all of them."""
    result = cited.result
    if isinstance(result, Answer):
        if citations:
            result = replace(result, citations=tuple(citations), confidence=citations[0].confidence)
        else:
            result = NoReliableAnswer((), result.notice)
    return DocumentsPart(replace(cited, result=result))


def show_documents(part: DocumentsPart) -> DocumentsPart:
    """Show the group; return what passed the check, so that only that can be saved."""
    st.subheader(DOCUMENTS_TITLE, anchor=False)
    cited = part.answer
    if cited is None:
        st.error(_DOCS_DOWN)
        return part
    if cited.found.unavailable:
        st.warning(_PARTIAL)
    documents = {hit.document.document_id: hit.document for hit in cited.found.hits}
    citations: list[Citation] = []
    if isinstance(cited.result, Answer):
        try:
            citations = _readable(list(cited.result.citations), documents)
        except Exception as exc:
            _log.error("document check failed: %s", type(exc).__name__)
            st.error(_DOCS_DOWN)
            return DocumentsPart()
    checked = _checked(cited, citations)
    if not citations:
        st.text(_NO_DOCUMENT)
        st.text(_APPROVED_ONLY)
        return checked
    if cited.found.weak:
        st.warning(WEAK_MATCH_NOTICE)
    for number, citation in enumerate(citations):
        document = documents[citation.document_id or ""]
        with st.expander(plain(f"{document.title} · {document.source}")):
            show_document_hit(citation, document, key=f"ask_local:{number}")
    return checked
