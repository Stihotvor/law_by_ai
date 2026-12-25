"""Checklist steps with a tick box per step, for the Ask page.

Step text can hold markup, so it is shown with ``st.text`` and the box has a fixed label.
A tick never runs in a widget callback: ``show_steps`` collects the changes and the page
applies them in the script body, after everything else of the run is done.

The widget key holds the stored state of the step and a write count of this session. When
another session changes a tick, or when a write fails, the box gets a new key and shows the
stored state again. So a box differs from the stored state only after a click of this user.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date
from typing import Protocol

import streamlit as st

from core.progress import Progress, ProgressStore, ProgressStoreError, StepTick
from ui.components.citations import show_source

_log = logging.getLogger(__name__)

# Session key: step id -> number of tick writes of this session (part of the widget key).
WRITES_KEY = "checklist_tick_writes"
NOT_SAVED = "The tick was not saved. Try again later."
OUTDATED = "The procedure changed. Ask again to see the current steps."
CHANGED = "Procedure changed after you ticked this step. Read it again, then untick and tick it."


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
    slug: str, revision: int | None, steps: Iterable[StepView], ticks: Ticks | None
) -> None:
    """Show the steps. No boxes when the ticks are unreadable or the revision is unknown."""
    for number, step in enumerate(steps, start=1):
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
