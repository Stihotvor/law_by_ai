"""Failed tasks page (admin): the tenant's failed tasks and a one-click re-run.

Stored text (task name, source, ids) is shown as data in a table, never as markdown.
Every failure shows one fixed text; the log holds class names only.
"""

from __future__ import annotations

import logging
from typing import Any

import streamlit as st

from core.failed_tasks import STATE_FAILED, FailedTask
from core.security.tenant import get_current_tenant
from tasks.celery_app import app
from ui.components.auth import get_store, require_admin
from ui.components.no_access import render_no_access
from ui.failed_tasks_service import RequeueSendError, rerun

_log = logging.getLogger(__name__)

_LIMIT = 100  # newest rows shown; the store caps a list at its own maximum
_FLASH_KEY = "failed_tasks_flash"
_LIST_ERROR = "Failed tasks cannot be read now."
_RERUN_ERROR = "Re-run failed. Try again later."
_QUEUE_DOWN = "The task is marked requeued but the queue was down. It was not sent."
_NOT_FAILED = "The task is not in state failed any more."
_DONE = "The task was queued again."
_EMPTY = "No failed tasks."


def _flash(kind: str, text: str) -> None:
    st.session_state[_FLASH_KEY] = (kind, text)


def _show_flash() -> None:
    flash = st.session_state.pop(_FLASH_KEY, None)
    if flash is None:
        return
    kind, text = flash
    (st.success if kind == "success" else st.error)(text)


def _click(store: Any, row: FailedTask) -> None:
    try:
        sent = rerun(store, app.send_task, row.id)
    except RequeueSendError:
        _flash("error", _QUEUE_DOWN)
    except PermissionError:
        render_no_access()
        st.stop()
    except Exception as exc:
        _log.error("failed task rerun failed: %s", type(exc).__name__)
        _flash("error", _RERUN_ERROR)
    else:
        _flash("success" if sent else "error", _DONE if sent else _NOT_FAILED)
    st.rerun()


def _show_row(store: Any, row: FailedTask) -> None:
    cols = st.columns([3, 2, 3, 2, 2, 2, 2, 1])
    values = (
        row.task_name,
        row.args.get("source", ""),
        row.args.get("external_id") or row.args.get("document_id") or row.args.get("url", ""),
        row.reason_code,
        row.error_class,
        row.state,
        row.created_at.strftime("%Y-%m-%d %H:%M"),
    )
    for col, value in zip(cols, values, strict=False):
        col.text(value)
    if row.state == STATE_FAILED and cols[7].button("Re-run", key=f"failed_rerun_{row.id}"):
        _click(store, row)


def _show_header() -> None:
    cols = st.columns([3, 2, 3, 2, 2, 2, 2, 1])
    names = ("Task", "Source", "Document", "Reason", "Error", "State", "Created")
    for col, name in zip(cols, names, strict=False):
        col.caption(name)


def _page() -> None:
    require_admin()
    st.title("Failed tasks")
    if not get_current_tenant():
        render_no_access()
        st.stop()
    _show_flash()
    try:
        store = get_store().failed_task_store()
        rows = store.list_failed(_LIMIT)
    except Exception as exc:
        _log.error("failed task list failed: %s", type(exc).__name__)
        st.error(_LIST_ERROR)
        st.stop()
    if not rows:
        st.caption(_EMPTY)
        return
    _show_header()
    for row in rows:
        _show_row(store, row)


_page()
