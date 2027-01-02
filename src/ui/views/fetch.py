"""Fetch page: an admin queues one document fetch or file upload and checks its status."""

from __future__ import annotations

import contextlib
import time
from pathlib import PurePosixPath
from typing import Any

import streamlit as st
from celery.backends.asynchronous import E_RETRY_LIMIT_EXCEEDED
from celery.states import READY_STATES
from kombu.exceptions import OperationalError
from redis.exceptions import ConnectionError as RedisConnectionError
from redis.exceptions import TimeoutError as RedisTimeoutError

from agents.fetch.errors import InvalidReferenceError
from agents.fetch.sources import SOURCES
from agents.fetch.web.urls import canonical_web_url
from core.security.tenant import get_current_tenant
from core.upload import (
    MAX_UPLOAD_BYTES,
    MAX_UPLOAD_MB,
    SLOT_SECONDS,
    UPLOAD_SUFFIXES,
    digest_of,
    put_upload,
    release_upload,
)
from tasks.celery_app import FETCH_DOCUMENT, FETCH_WEB_PAGE, SAVE_UPLOAD, app
from ui.components.auth import admin_only, require_admin
from ui.components.fetch_status import POLL_SECONDS, failure_text, result_text, wait_text

WEB_PAGE = "web"  # the choice for a web page address; no registered source has this name
TASK_KEY = "fetch_task_id"
SOURCE_KEY = "fetch_source"
EXTERNAL_ID_KEY = "fetch_external_id"
STARTED_KEY = "fetch_started_at"
STOPPED_KEY = "fetch_poll_stopped"
RETRY_KEY = "fetch_retry"
# Number in the key of the upload box: a new key gives an empty box.
UPLOAD_BOX_KEY = "fetch_upload_box"
_OUTAGE_ERRORS = (OperationalError, RedisConnectionError, RedisTimeoutError)
_STATUS_DOWN = "Task status is not available. Try again later."
_QUEUE_DOWN = "Task queue is not available. Try again later."
_BUSY = "Another upload is waiting. Try again shortly."
_UPLOAD_NOTICE = (
    "Everyone who uses this server can read the file after it is approved, so it must hold "
    "no personal data. Its text stays in the version history also after a rejection or a "
    "delete. A scan is sent to Mistral when this server reads scans with it."
)


def _send(name: str, args: list[str], **options: Any) -> str | None:
    """Send a task and return its id; show an error and return None if the queue is down."""
    tenant = get_current_tenant()
    # The header lets the failure hook file the failure under this tenant.
    if tenant:
        options["headers"] = {"tenant_id": tenant}
    try:
        result = app.send_task(name, args=args, **options)
    except _OUTAGE_ERRORS:
        st.error(_QUEUE_DOWN)
    except RuntimeError as exc:
        # Celery raises a bare RuntimeError with this message when send_task
        # cannot reconnect to the Redis result backend; any other one is a bug.
        if str(exc) != E_RETRY_LIMIT_EXCEEDED:
            raise
        st.error("Task result store is not reachable. Restart the Celery services.")
    else:
        return str(result.id)
    return None


def _follow(task_id: str) -> None:
    """Show the status of *task_id* from now on."""
    st.session_state[TASK_KEY] = task_id
    st.session_state[STARTED_KEY] = time.monotonic()
    st.session_state[STOPPED_KEY] = False


@admin_only
def _queue(source: str, external_id: str) -> bool:
    """Send the fetch task and store its data.

    Return False and show an error if the queue is down.
    """
    if source == WEB_PAGE:
        task_id = _send(FETCH_WEB_PAGE, [external_id])
    else:
        task_id = _send(FETCH_DOCUMENT, [source, external_id])
    if task_id is None:
        return False
    st.session_state[SOURCE_KEY] = source
    st.session_state[EXTERNAL_ID_KEY] = external_id
    _follow(task_id)
    return True


@admin_only
def _queue_upload(name: str, data: bytes) -> bool:
    """Put the file in the upload slot and send its task. False and an error when it cannot."""
    try:
        if not put_upload(data):
            st.error(_BUSY)
            return False
        sent = False
        try:
            # The file name stays out of the worker log and the task events.
            task_id = _send(
                SAVE_UPLOAD,
                [name, digest_of(data)],
                expires=SLOT_SECONDS,
                argsrepr="('<upload>',)",
                kwargsrepr="{}",
            )
            sent = task_id is not None
        finally:
            if not sent:
                release_upload(data)
    except (RedisConnectionError, RedisTimeoutError):
        # Redis may have taken the bytes and lost the reply. Only these bytes are freed.
        with contextlib.suppress(RedisConnectionError, RedisTimeoutError):
            release_upload(data)
        st.error(_QUEUE_DOWN)
        return False
    if task_id is None:
        return False
    # The bytes are gone after the task, so an upload has no Retry.
    st.session_state.pop(SOURCE_KEY, None)
    st.session_state.pop(EXTERNAL_ID_KEY, None)
    _follow(task_id)
    return True


def _submit_upload() -> bool:
    """Show the upload form and queue the file on submit. True only when queuing failed.

    A queued file reruns the page, so the box is empty again.
    """
    with st.form("upload"):
        st.subheader("Upload a file")
        file = st.file_uploader(
            "PDF, Word (.docx), text or image file",
            type=[suffix.lstrip(".") for suffix in UPLOAD_SUFFIXES],
            max_upload_size=MAX_UPLOAD_MB,
            key=f"fetch_upload_{st.session_state.get(UPLOAD_BOX_KEY, 0)}",
        )
        at_file = st.empty()
        st.caption(_UPLOAD_NOTICE)
        submitted = st.form_submit_button("Upload file")
    if not submitted:
        return False
    if file is None:
        at_file.error("Choose a file first.")
        return True
    # The widget limits are not a control: check before the bytes are read.
    if PurePosixPath(file.name).suffix.lower() not in UPLOAD_SUFFIXES:
        at_file.error(result_text({"status": "upload_format"})[0])
        return True
    if file.size > MAX_UPLOAD_BYTES:
        at_file.error(result_text({"status": "upload_too_big"})[0])
        return True
    if not _queue_upload(file.name, file.getvalue()):
        return True
    st.session_state[UPLOAD_BOX_KEY] = st.session_state.get(UPLOAD_BOX_KEY, 0) + 1
    st.rerun()
    return False  # unreachable: st.rerun() raises


def _retry_if_asked() -> bool:
    """Queue the stored fetch again after a Retry click. True only when queuing failed."""
    asked = st.session_state.pop(RETRY_KEY, False)
    if not asked or SOURCE_KEY not in st.session_state or EXTERNAL_ID_KEY not in st.session_state:
        return False
    return not _queue(st.session_state[SOURCE_KEY], st.session_state[EXTERNAL_ID_KEY])


def _submit_form() -> bool:
    """Show the fetch form and queue the task on submit. True only when queuing failed."""
    with st.form("fetch"):
        source = st.selectbox(
            "Source",
            (*SOURCES.names(), WEB_PAGE),
            format_func=lambda name: "Web page" if name == WEB_PAGE else name,
        )
        entered = st.text_input("Document id or URL (for example DU/2024/1)").strip()
        at_id = st.empty()
        st.caption("For a web page, enter its https address.")
        submitted = st.form_submit_button("Fetch document", type="primary")
    if not submitted:
        return False
    if not entered:
        at_id.error("Enter a document id.")
        return False
    if source == WEB_PAGE:
        address = canonical_web_url(entered)
        if address is None:
            at_id.error(result_text({"status": "invalid_url"})[0])
            return False
        return not _queue(source, address)
    try:
        external_id = SOURCES.get(source).to_external_id(entered)
    except InvalidReferenceError:
        at_id.error(result_text({"status": "invalid"})[0])
        return False
    return not _queue(source, external_id)


def _show_failure(error: object) -> None:
    st.error(failure_text(error))
    has_fetch = SOURCE_KEY in st.session_state and EXTERNAL_ID_KEY in st.session_state
    if has_fetch and st.button("Retry"):
        st.session_state[RETRY_KEY] = True
        st.rerun(scope="app")


def _show_success(payload: object) -> None:
    if not isinstance(payload, dict):
        return
    text, is_error = result_text(payload)
    if is_error:
        st.error(text)
    else:
        st.text(text)


def _show_state(task_id: str, state: str, result: object, elapsed: float) -> None:
    st.markdown(f"Task `{task_id}`: **{state}**")
    if state == "PENDING":
        st.info(wait_text(elapsed)[0])
    elif state == "FAILURE":
        _show_failure(result)
    elif state == "REVOKED":
        st.error("Fetch failed.")
    elif state == "SUCCESS":
        _show_success(result)


def _stop_polling() -> None:
    """Stop the timer; one extra full run the first time so the fragment loses its timer."""
    was_stopped = st.session_state.get(STOPPED_KEY) is True
    st.session_state[STOPPED_KEY] = True
    if not was_stopped:
        st.rerun(scope="app")


def _show_status(task_id: str) -> None:
    """Show the task state without waiting for the result, and stop polling when done."""
    started = st.session_state.setdefault(STARTED_KEY, time.monotonic())
    result = app.AsyncResult(task_id)
    try:
        state = result.state
    except _OUTAGE_ERRORS:
        elapsed = time.monotonic() - started
        st.markdown(f"Task `{task_id}`")
        st.error(_STATUS_DOWN)
        final = False
    else:
        # Read the result only for the states that show it; never wait for it.
        elapsed = time.monotonic() - started
        final = state in READY_STATES
        _show_state(
            task_id, state, result.result if state in {"SUCCESS", "FAILURE"} else None, elapsed
        )
    if final or wait_text(elapsed)[1]:
        _stop_polling()


st.title("Fetch a document")
require_admin()
_queue_failed = _retry_if_asked()
_queue_failed = _submit_form() or _queue_failed
_queue_failed = _submit_upload() or _queue_failed
if TASK_KEY in st.session_state:
    if not _queue_failed:
        _stopped = st.session_state.get(STOPPED_KEY) is True
        st.fragment(run_every=None if _stopped else POLL_SECONDS)(_show_status)(
            st.session_state[TASK_KEY]
        )
    st.button("Refresh status")
