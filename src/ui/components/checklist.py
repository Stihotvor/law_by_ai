"""Checklist steps with a tick box per step, and the Markdown download, for the Ask page.

Step text can hold markup, so it is shown with ``st.text`` and the box has a fixed label.
A tick never runs in a widget callback: ``show_steps`` collects the changes and the page
applies them in the script body, after everything else of the run is done.

The widget key holds the stored state of the step and a write count of this session. When
another session changes a tick, or when a write fails, the box gets a new key and shows the
stored state again. So a box differs from the stored state only after a click of this user.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol
from urllib.parse import quote as url_quote
from urllib.parse import urlparse

import streamlit as st

from core.citations import Citation
from core.notices import NOT_LEGAL_ADVICE_NOTICE
from core.procedures import Procedure, StepTranslation, TranslationLanguage, shown
from core.progress import Progress, ProgressStore, ProgressStoreError, StepTick
from ui.components.citations import PROCEDURE_DRAFT_NOTICE, show_source

_log = logging.getLogger(__name__)

# Session key: step id -> number of tick writes of this session (part of the widget key).
WRITES_KEY = "checklist_tick_writes"
NOT_SAVED = "The tick was not saved. Try again later."
OUTDATED = "The procedure changed. Ask again to see the current steps."
CHANGED = "Procedure changed after you ticked this step. Read it again, then untick and tick it."


# Characters that can start Markdown or HTML inside a line of the download.
_MARKUP = re.compile(r"([\\`*_{}\[\]()#+.!|~\-])")


class StepView(Protocol):
    """What the page shows of a step; the agent step and the stored step both fit."""

    @property
    def key(self) -> str: ...
    @property
    def text(self) -> str: ...
    @property
    def source_url(self) -> str: ...
    @property
    def last_checked(self) -> date: ...
    @property
    def verify_with_office(self) -> str: ...


@dataclass(frozen=True)
class StepChange:
    """One click of the user: tick or untick a step of a procedure revision."""

    slug: str
    step_key: str
    revision: int
    ticked: bool


@dataclass
class Ticks:
    """The stored ticks of the user, and the changes made in this run."""

    progress: Progress
    changes: list[StepChange] = field(default_factory=list)


def _step_id(slug: str, step_key: str) -> str:
    return f"{slug}/{step_key}"


def _show_box(ticks: Ticks, slug: str, revision: int, step_key: str, number: int) -> None:
    tick: StepTick | None = ticks.progress.get(slug, {}).get(step_key)
    state = "open" if tick is None else tick.confirmed_at.isoformat()
    step_id = _step_id(slug, step_key)
    writes = st.session_state.get(WRITES_KEY, {}).get(step_id, 0)
    ticked = st.checkbox(
        f"Step {number} done",
        value=tick is not None,
        key=f"tick/{step_id}/{state}/{writes}",
    )
    if ticked != (tick is not None):
        ticks.changes.append(StepChange(slug, step_key, revision, ticked))
    if tick is None:
        return
    st.text(f"Ticked on {tick.confirmed_at:%Y-%m-%d}")
    if tick.revision != revision:
        st.text(CHANGED)


def show_steps(
    slug: str,
    revision: int | None,
    steps: Iterable[StepView],
    ticks: Ticks | None,
    *,
    start: int = 1,
) -> None:
    """Show the steps, numbered from *start*.

    No boxes when the ticks are unreadable or the revision is unknown.
    """
    for number, step in enumerate(steps, start=start):
        if ticks is not None and revision is not None:
            _show_box(ticks, slug, revision, step.key, number)
        st.text(step.text)
        show_source(step.source_url)
        st.text("Verify with the office: " + step.verify_with_office)
        st.text(f"Last checked: {step.last_checked.isoformat()}")


def _apply_one(store: ProgressStore, user_id: str, change: StepChange) -> str | None:
    try:
        if not change.ticked:
            store.withdraw(user_id, change.slug, change.step_key)
        elif not store.confirm(user_id, change.slug, change.step_key, change.revision):
            return OUTDATED
    except (ProgressStoreError, ValueError) as exc:
        _log.error("tick save failed: %s", type(exc).__name__)
        return NOT_SAVED
    return None


def apply_changes(store: ProgressStore, user_id: str, changes: Iterable[StepChange]) -> str | None:
    """Write every change; return the fixed text of the last problem, or ``None``.

    Raises ``PrincipalRequiredError`` when no tenant is set (the page shows no access).
    """
    problem = None
    writes = dict(st.session_state.get(WRITES_KEY, {}))
    for change in changes:
        step_id = _step_id(change.slug, change.step_key)
        writes[step_id] = writes.get(step_id, 0) + 1
        problem = _apply_one(store, user_id, change) or problem
    st.session_state[WRITES_KEY] = writes
    return problem


def plain(text: str) -> str:
    """One line of Markdown that reads as *text*: no new block, link or HTML."""
    line = " ".join(text.split()).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
    return _MARKUP.sub(r"\\\1", line)


def _link(url: str) -> str:
    """The rule of ``show_source``: link an ``https`` URL, else plain text.

    Parentheses are percent-encoded: a ``)`` would end the link and start new Markdown.
    """
    if urlparse(url).scheme.lower() == "https":
        return f"[Source]({url_quote(url, safe=':/?#[]@!$&*+,;=%~-._')})"
    return f"Source: {plain(url)}"


def _saved_office(citation: Citation) -> list[str]:
    """The stored office note and check date; nothing for an answer saved without them."""
    if citation.verify_with_office is None or citation.last_checked is None:
        return []
    return [
        f"Verify with the office: {plain(citation.verify_with_office)}",
        f"Last checked: {plain(citation.last_checked.isoformat())}",
    ]


def show_saved_office(citation: Citation) -> None:
    """The same two lines on the page, as plain text."""
    if citation.verify_with_office is None or citation.last_checked is None:
        return
    st.text("Verify with the office: " + citation.verify_with_office)
    st.text(f"Last checked: {citation.last_checked.isoformat()}")


def _document(title: str, notice: str, header: list[str], steps: list[list[str]]) -> str:
    blocks = [f"# {plain(title)}", notice, PROCEDURE_DRAFT_NOTICE]
    blocks.append("\n".join(f"- {line}" for line in header))
    for number, lines in enumerate(steps, start=1):
        marker = f"{number}. "
        indent = " " * len(marker)  # else step 10 and later lose their source lines
        blocks.append("\n\n".join([marker + lines[0], *(indent + x for x in lines[1:])]))
    return "\n\n".join(blocks) + "\n"


def checklist_markdown(
    title: str,
    steps: Iterable[StepView],
    *,
    question: str,
    asked_on: date,
    confidence: float,
    note: str | None = None,
) -> str:
    """The download of a new checklist."""
    header = [
        f"Date: {asked_on.isoformat()}",
        f"Question: {plain(question)}",
        f"Confidence: {confidence:.2f}",
        *([plain(note)] if note is not None else []),
    ]
    body = [
        [
            plain(step.text),
            _link(step.source_url),
            f"Verify with the office: {plain(step.verify_with_office)}",
            f"Last checked: {plain(step.last_checked.isoformat())}",
        ]
        for step in steps
    ]
    return _document(title, NOT_LEGAL_ADVICE_NOTICE, header, body)


def saved_answer_markdown(
    citations: Iterable[Citation],
    *,
    question: str,
    answered_on: date,
    confidence: float,
    notice: str,
    slug: str | None,
    revision: int | None,
    warning: str | None = None,
) -> str:
    """The download of a saved answer: the stored steps only, not the current procedure."""
    header = [f"Date: {answered_on.isoformat()}", f"Question: {plain(question)}"]
    header.append(f"Confidence: {confidence:.2f}")
    if slug is not None:
        header.append(f"Procedure: {slug}, revision {revision}")
    if warning is not None:
        header.append(plain(warning))
    body = [[plain(c.quote), _link(c.source_url), *_saved_office(c)] for c in citations]
    title = f"Checklist {slug}" if slug else "Checklist"
    return _document(title, plain(notice), header, body)


LANGUAGE_NAMES = {"en": "English", "uk": "Ukrainian"}


def translation_lines(
    translations: Mapping[TranslationLanguage, StepTranslation],
) -> list[tuple[str, str]]:
    """Return (label, text) for each translated field of a step, by language."""
    lines: list[tuple[str, str]] = []
    for language, found in sorted(translations.items()):
        name = LANGUAGE_NAMES[language]
        if found.text is not None:
            lines.append((name, found.text))
        if found.verify_with_office is not None:
            lines.append((f"{name} office note", found.verify_with_office))
    return lines


def procedure_markdown(procedure: Procedure) -> str:
    """The download of a procedure: its steps as the reader sees them. Aliases are left out."""
    header = [f"Procedure: {procedure.slug}, revision {procedure.revision}"]
    view = shown(procedure, "en")  # the app is in English
    if view.note is not None:
        header.append(plain(view.note))
    body = [
        [
            plain(step.text),
            *([f"Polish: {plain(step.text_pl)}"] if step.text_pl is not None else []),
            *(f"{label}: {plain(text)}" for label, text in translation_lines(step.translations)),
            _link(step.source_url),
            f"Verify with the office: {plain(step.verify_with_office)}",
            f"Last checked: {plain(step.last_checked.isoformat())}",
        ]
        for step in procedure.steps
    ]
    return _document(view.title, NOT_LEGAL_ADVICE_NOTICE, header, body)


def show_download(data: str, slug: str | None, day: date, *, key: str) -> None:
    """Offer *data* as a file; the click does not rerun the page."""
    st.download_button(
        "Download checklist",
        data=data,
        file_name=f"ask-checklist-{slug or 'answer'}-{day.isoformat()}.md",
        mime="text/markdown",
        key=key,
        on_click="ignore",
        type="tertiary",
    )
