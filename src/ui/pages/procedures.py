"""Procedures page: an admin uploads a procedure YAML file and sees the revision history.

The page is a thin layer over ``ProcedureService``. The file name and the error
reason can hold user-controlled text, so errors are shown with ``st.text``, never
as markdown. The page never shows file content, SQL, a stack trace or a path.

The import runs in the script body after ``require_admin``, never in a widget
callback: Streamlit runs callbacks before the script, so a callback would skip
the auth checks of this rerun.
"""

from __future__ import annotations

import logging

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from core.procedures import (
    MAX_YAML_BYTES,
    ImportResult,
    ProcedureService,
    ProcedureStoreError,
    ProcedureValidationError,
)
from core.security import PrincipalRequiredError
from ui.components.auth import get_store, require_admin

_log = logging.getLogger(__name__)

_STORE_ERROR = "Procedure store error. Try again later."
_HISTORY_ERROR = "Could not load the revision history."
_SIGN_IN = "Session expired. Sign in again."
_TOO_LARGE = f"File is too large. The limit is {MAX_YAML_BYTES // 1024} KiB."
_STORE_ERRORS = (ProcedureStoreError, ValueError, SQLAlchemyError)


def _service() -> ProcedureService | None:
    """Build the service on each rerun: ``close()`` resets the engine, so never cache it.

    Any failure of the wiring step shows the fixed store message and returns None.
    Only the class name is logged.
    """
    try:
        return ProcedureService(get_store().procedure_repository())
    except Exception as exc:
        _log.error("procedure wiring failed: %s", type(exc).__name__)
        st.error(_STORE_ERROR)
        return None


def validation_text(exc: ProcedureValidationError) -> str:
    """Return the plain-text line for a validation error: the step key or "procedure"."""
    where = f"step {exc.step_key}" if exc.step_key is not None else "procedure"
    return f"{where}: {exc.reason}"


def _show_validation(exc: ProcedureValidationError) -> None:
    st.error("The procedure file is not valid.")
    st.text(validation_text(exc))


def _show_error(exc: Exception) -> None:
    """Show the fixed message for *exc*; session loss also stops the script."""
    if isinstance(exc, ProcedureValidationError):
        _show_validation(exc)
    elif isinstance(exc, PrincipalRequiredError):
        st.error(_SIGN_IN)
        st.stop()
    else:
        _log.error("procedure import failed: %s", type(exc).__name__)
        st.error(_STORE_ERROR)


def _show_result(result: ImportResult) -> None:
    outcome = "new revision" if result.changed else "unchanged"
    st.success(f"{result.slug}: revision {result.revision}, {outcome}")


def _show_history(slug: str) -> None:
    service = _service()
    if service is None:
        return
    try:
        revisions = service.list_revisions(slug)
    except PrincipalRequiredError:
        st.error(_SIGN_IN)
        st.stop()
    except _STORE_ERRORS as exc:
        _log.error("procedure history failed: %s", type(exc).__name__)
        st.error(_HISTORY_ERROR)
        return
    if not revisions:
        st.caption("No revisions to show.")
        return
    st.dataframe(
        [{"Revision": r.revision, "Actor": r.actor, "Time": r.created_at} for r in revisions],
        hide_index=True,
    )


def _upload_form() -> None:
    with st.form("upload_procedure"):
        file = st.file_uploader("Procedure YAML file", type=["yaml", "yml"])
        submitted = st.form_submit_button("Import")
    if not submitted:
        return
    if file is None:
        st.warning("Choose a YAML file first.")
        return
    # The type filter is not a control: check the size before the bytes are read.
    if file.size > MAX_YAML_BYTES:
        st.error(_TOO_LARGE)
        return
    service = _service()
    if service is None:
        return
    try:
        result = service.import_procedure_bytes(file.getvalue(), source=file.name)
    except (ProcedureValidationError, PrincipalRequiredError, *_STORE_ERRORS) as exc:
        _show_error(exc)
        return
    _show_result(result)
    _show_history(result.slug)


require_admin()
st.title("Procedures")
_upload_form()
