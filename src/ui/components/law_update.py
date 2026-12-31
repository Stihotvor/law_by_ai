"""The "Update laws now" button of Home: an admin queues ``update_law_versions`` and sees
the counts.

The worker does the work. The page shows fixed texts only, never an exception message.
"""

from __future__ import annotations

import time
from collections.abc import Callable, Mapping

import streamlit as st
from celery.backends.asynchronous import E_RETRY_LIMIT_EXCEEDED
from celery.states import FAILURE, READY_STATES, STARTED, SUCCESS
from kombu.exceptions import OperationalError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from core.security.rbac import is_admin
from tasks.celery_app import UPDATE_LAW_VERSIONS, app
from ui.components.auth import admin_only, current_role

TASK_KEY = "law_update_task"
STARTED_KEY = "law_update_started_at"
RESULT_KEY = "law_update_result"
_POLL_SECONDS = 2
# Seconds a click stays valid in the queue: an update must not start long after it.
_EXPIRES_SECONDS = 3600
# Seconds after which the page stops asking; a build of all laws takes minutes.
_GIVE_UP_SECONDS = 1800
_OUTAGE_ERRORS = (OperationalError, RedisConnectionError, RedisTimeoutError)

_QUEUE_DOWN = "Task queue is not available. Try again later."
_STATUS_DOWN = "Task status is not available. Try again later."
_QUEUED = "The update is queued."
_RUNNING = "The update is running."
_GAVE_UP = "No result yet. The update may still run. Look in the worker log."
_FAILED = "The update failed. Look in the worker log."
_NOT_RUN = "The update did not run. Try again."
_BUSY = "Another update is already running. Nothing was changed."
_NO_LAWS = "No law is set to be updated (LAW_VERSIONS)."
_DATE_NOTE = (
    "A date can stay old after a good update, when an amendment cannot be placed in the text."
)


def _summary(counts: Mapping[str, object]) -> list[str]:
    if counts.get("busy"):  # a busy run has all counts 0 too, so it comes first
        return [_BUSY]
    saved, unchanged, failed, unindexed = (
        counts.get(key, 0) for key in ("saved", "unchanged", "failed", "unindexed")
    )
    if not (saved or unchanged or failed or unindexed):
        return [_NO_LAWS]
    return [
        f"Update finished. Saved: {saved}, unchanged: {unchanged}, failed: {failed},"
        f" not indexed: {unindexed}.",
        _DATE_NOTE,
    ]


@admin_only
def _queue() -> None:
    try:
        sent = app.send_task(UPDATE_LAW_VERSIONS, expires=_EXPIRES_SECONDS, retry=False)
    except _OUTAGE_ERRORS:
        st.session_state[RESULT_KEY] = [_QUEUE_DOWN]
        return
    except RuntimeError as exc:
        # Celery raises a bare RuntimeError with this message when send_task cannot
        # reconnect to the Redis result backend; any other one is a bug.
        if str(exc) != E_RETRY_LIMIT_EXCEEDED:
            raise
        st.session_state[RESULT_KEY] = [_QUEUE_DOWN]
        return
    st.session_state.pop(RESULT_KEY, None)
    st.session_state[TASK_KEY] = sent.id
    st.session_state[STARTED_KEY] = time.monotonic()


def _finish(lines: list[str], on_done: Callable[[], None]) -> None:
    """Keep the outcome and reload the whole page, so that the dates are new."""
    st.session_state.pop(TASK_KEY, None)
    st.session_state[RESULT_KEY] = lines
    on_done()
    st.rerun(scope="app")


def _status(on_done: Callable[[], None]) -> None:
    task_id = st.session_state.get(TASK_KEY)
    if task_id is None:
        return
    result = app.AsyncResult(task_id)
    try:
        state = result.state
        counts = result.result if state == SUCCESS else None
    except _OUTAGE_ERRORS:
        state, counts = None, None
    if state == SUCCESS and isinstance(counts, Mapping):
        _finish(_summary(counts), on_done)
    elif state in READY_STATES:  # failed, or revoked because it expired
        _finish([_FAILED if state == FAILURE else _NOT_RUN], on_done)
    elif time.monotonic() - st.session_state[STARTED_KEY] > _GIVE_UP_SECONDS:
        _finish([_GAVE_UP], on_done)
    elif state is None:
        st.text(_STATUS_DOWN)
    else:
        st.text(_RUNNING if state == STARTED else _QUEUED)


def render_law_update(on_done: Callable[[], None]) -> None:
    """Show the button and the state of this session's run; nothing for a non-admin."""
    if not is_admin(current_role()):
        return
    pending = TASK_KEY in st.session_state
    # The callback runs before the script, so the button is disabled at once.
    st.button("Update laws now", on_click=_queue, disabled=pending)
    for line in st.session_state.get(RESULT_KEY, []):
        st.text(line)
    if pending:
        st.fragment(run_every=_POLL_SECONDS)(_status)(on_done)
