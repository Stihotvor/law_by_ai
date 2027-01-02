"""Procedures page: users read procedures; an admin also sees history, uploads and
approves drafts.

The page is a thin layer over ``ProcedureService``. Data text, the file name and
the error reason can hold user-controlled text, so they are shown with
``st.text``, never as markdown. The page never shows file content, SQL, a stack
trace or a path.

The import and the approval run in the script body after ``app.py`` signed the user in (it reads the
session user with ``get_current_user``), never in a widget callback: Streamlit runs
callbacks before the script, so a callback would skip the auth checks of this rerun.
"""

from __future__ import annotations

import logging
from collections.abc import Callable

import streamlit as st
from sqlalchemy.exc import SQLAlchemyError

from core.procedures import (
    MAX_YAML_BYTES,
    ApprovalRefusedError,
    ImportResult,
    PendingDraft,
    Procedure,
    ProcedureNotFoundError,
    ProcedureService,
    ProcedureStoreError,
    ProcedureSummary,
    ProcedureValidationError,
    RevisionInfo,
    revision_yaml,
    shown,
    title_in,
)
from core.security import PrincipalRequiredError
from core.security.rbac import is_admin
from core.textdiff import from_unified
from ui.components.auth import admin_only, get_current_user, get_store
from ui.components.checklist import procedure_markdown, translation_lines
from ui.components.citations import PROCEDURE_DRAFT_NOTICE, show_source
from ui.components.comparison import show_comparison

_log = logging.getLogger(__name__)

_NOT_FOUND = "Procedure not found."
_EMPTY = "No procedures yet."
_SLUG_KEY = "procedure_slug"
_FLASH_KEY = "procedures_flash"
_APPROVED_KEY = "procedures_approved"
_UPLOADED_KEY = "procedures_uploaded"
# Number in the key of the upload box: a new key gives an empty box.
_BOX_KEY = "procedures_upload_box"

_STORE_ERROR = "Procedure store error. Try again later."
_HISTORY_ERROR = "Could not load the revision history."
_DRAFTS_ERROR = "Could not load the drafts."
_NO_DRAFTS = "No drafts wait for approval."
_DRAFT_GONE = "This draft no longer exists."
_REFUSED = "You may not approve this draft. Ask another admin."
_REVISION_ERROR = "Could not load the revision."
_SAME_REVISION = "Choose two different revisions."
_NO_DIFFERENCE = "The two revisions have the same content."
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
        _log.error("procedure write failed: %s", type(exc).__name__)
        st.error(_STORE_ERROR)


def _show_result(result: ImportResult) -> None:
    outcome = f"new {result.state}" if result.changed else f"unchanged, {result.state}"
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
        [
            {
                "Revision": r.revision,
                "State": r.state.value,
                "Actor": r.actor,
                "Time": r.created_at,
                "Approved by": r.approved_by,
                "Approved at": r.approved_at,
            }
            for r in revisions
        ],
        hide_index=True,
    )
    _show_revision(service, slug, revisions)
    if len(revisions) > 1:
        _show_diff(service, slug, revisions)


def _show_other_history(slug: str) -> None:
    """Show the history of a procedure that is not the selected one."""
    st.caption(f"History of {slug}:")
    _show_history(slug)


def _choose_revision(label: str, slug: str, revisions: list[RevisionInfo]) -> int | None:
    """Select one listed revision. The key holds the slug, so another slug starts empty."""
    numbers = [r.revision for r in revisions]
    return st.selectbox(label, numbers, index=None, key=f"{label} {slug}")


def _show_yaml(text: str) -> None:
    st.code(text, language="yaml")


def _diff_of(old: int, new: int, key: str) -> Callable[[str], None]:
    """Show a diff of revisions *old* and *new* inside the text."""

    def show(text: str) -> None:
        labels = (f"Revision {old}", f"Revision {new}")
        show_comparison(from_unified(text), labels=labels, key=key)

    return show


def _show_loaded(load: Callable[[], str], show: Callable[[str], None]) -> bool:
    """Show the text from *load* with *show*, or the fixed error text.

    Return False if the load failed.
    """
    try:
        text = load()
    except PrincipalRequiredError:
        st.error(_SIGN_IN)
        st.stop()
    except (ProcedureNotFoundError, *_STORE_ERRORS) as exc:
        _log.error("procedure revision failed: %s", type(exc).__name__)
        st.error(_REVISION_ERROR)
        return False
    if text:
        show(text)
    else:
        st.caption(_NO_DIFFERENCE)
    return True


def _show_revision(service: ProcedureService, slug: str, revisions: list[RevisionInfo]) -> None:
    chosen = _choose_revision("Show revision", slug, revisions)
    if chosen is not None:
        _show_loaded(lambda: revision_yaml(service.get_revision(slug, chosen)), _show_yaml)


def _show_diff(service: ProcedureService, slug: str, revisions: list[RevisionInfo]) -> None:
    left, right = st.columns(2)
    with left:
        old = _choose_revision("Compare revision", slug, revisions)
    with right:
        new = _choose_revision("With revision", slug, revisions)
    if old is None or new is None:
        return
    if old == new:
        st.caption(_SAME_REVISION)
        return
    _show_loaded(lambda: service.diff_revisions(slug, old, new), _diff_of(old, new, f"side {slug}"))


def _show_drafts(service: ProcedureService, uploaded: str | None) -> None:
    """List the waiting drafts, show the chosen one and offer its approval.

    The history of *uploaded* is on the page already.
    """
    st.subheader("Drafts")
    try:
        drafts = service.list_drafts()
    except PrincipalRequiredError:
        st.error(_SIGN_IN)
        st.stop()
    except _STORE_ERRORS as exc:
        _log.error("procedure drafts failed: %s", type(exc).__name__)
        st.error(_DRAFTS_ERROR)
        return
    if not drafts:
        st.caption(_NO_DRAFTS)
        return
    st.dataframe(
        [
            {
                "Slug": d.slug,
                "Revision": d.revision,
                "Current revision": d.current_revision,
                "Actor": d.actor,
                "Time": d.created_at,
            }
            for d in drafts
        ],
        hide_index=True,
    )
    by_label = {f"{d.slug}, revision {d.revision}": d for d in drafts}
    chosen = st.selectbox("Review draft", list(by_label), index=None)
    if chosen is not None:
        draft = by_label[chosen]
        # The reader list has no procedure with drafts only, so its history is here.
        if draft.current_revision is None and draft.slug != uploaded:
            _show_other_history(draft.slug)
        _review_draft(service, draft)


def _review_draft(service: ProcedureService, draft: PendingDraft) -> None:
    """Show what the approval publishes. A revision never changes, so this is exact."""
    slug, revision, current = draft.slug, draft.revision, draft.current_revision
    shown = _show_loaded(lambda: revision_yaml(service.get_revision(slug, revision)), _show_yaml)
    if current is not None:
        st.caption(f"Changes from the current revision {current}:")
        shown &= _show_loaded(
            lambda: service.diff_revisions(slug, current, revision),
            _diff_of(current, revision, f"side draft {slug}"),
        )
    if not shown:
        return
    # The key holds all that the admin saw. If another draft took the number, or another revision
    # became current, the click is lost and the page shows the new content first.
    key = f"approve {slug} {revision} {draft.created_at.isoformat()} {current}"
    if st.button("Approve draft", key=key):
        _approve(service, slug, revision)


@admin_only
def _approve(service: ProcedureService, slug: str, revision: int) -> None:
    try:
        approved = service.approve_revision(slug, revision)
    except ProcedureNotFoundError:
        st.error(_DRAFT_GONE)
        return
    except ApprovalRefusedError:
        st.error(_REFUSED)
        return
    except (PrincipalRequiredError, *_STORE_ERRORS) as exc:
        _show_error(exc)
        return
    st.session_state[_APPROVED_KEY] = f"{slug}: revision {approved.revision} approved"
    st.rerun()


@admin_only
def _upload_form() -> None:
    with st.form("upload_procedure"):
        file = st.file_uploader(
            "Procedure YAML file",
            type=["yaml", "yml"],
            max_upload_size=1,
            key=f"procedures_file_{st.session_state.get(_BOX_KEY, 0)}",
        )
        at_file = st.empty()
        submitted = st.form_submit_button("Import procedure", type="primary")
    if not submitted:
        return
    if file is None:
        at_file.warning("Choose a YAML file first.")
        return
    # The type filter is not a control: check the size before the bytes are read.
    if file.size > MAX_YAML_BYTES:
        at_file.error(_TOO_LARGE)
        return
    service = _service()
    if service is None:
        return
    try:
        result = service.import_procedure_bytes(file.getvalue(), source=file.name)
    except (ProcedureValidationError, PrincipalRequiredError, *_STORE_ERRORS) as exc:
        with at_file.container():
            _show_error(exc)
        return
    # Rerun so the table and the detail show the new revision; the result is shown once.
    st.session_state[_FLASH_KEY] = result
    st.session_state[_UPLOADED_KEY] = result.slug
    st.session_state[_BOX_KEY] = st.session_state.get(_BOX_KEY, 0) + 1
    st.rerun()


def _load_summaries(service: ProcedureService) -> list[ProcedureSummary] | None:
    try:
        return service.list_procedures()
    except _STORE_ERRORS as exc:
        _log.error("procedure list failed: %s", type(exc).__name__)
        st.error(_STORE_ERROR)
        return None


def _show_table(summaries: list[ProcedureSummary]) -> None:
    st.dataframe(
        [
            {
                "Title": title_in(p.title, p.translations, "en"),  # the page is in English
                "Slug": p.slug,
                "Revision": p.revision,
                "Updated": p.updated_at,
            }
            for p in summaries
        ],
        hide_index=True,
    )


def _show_steps(procedure: Procedure) -> None:
    note = shown(procedure, "en").note  # the page is in English
    if note is not None:
        st.text(note)
    for step in procedure.steps:
        st.text(step.key)
        st.text(step.text)
        if step.text_pl is not None:
            st.text("Polish:")
            st.text(step.text_pl)
        for label, text in translation_lines(step.translations):
            st.text(f"{label}:")
            st.text(text)
        st.text(f"Office note: {step.verify_with_office}")
        st.text(f"Last checked: {step.last_checked.isoformat()}")
        show_source(step.source_url)


def _show_detail(service: ProcedureService, slug: str) -> None:
    try:
        procedure = service.get_procedure(slug)
    except _STORE_ERRORS as exc:
        _log.error("procedure read failed: %s", type(exc).__name__)
        st.error(_STORE_ERROR)
        return
    if procedure is None:
        st.warning(_NOT_FOUND)
        return
    _show_steps(procedure)
    st.download_button(
        "Download as Markdown",
        data=procedure_markdown(procedure),
        file_name=f"procedure-{procedure.slug}-r{procedure.revision}.md",
        mime="text/markdown",
        key=f"download {procedure.slug} {procedure.revision}",
        on_click="ignore",
        type="tertiary",
    )


def _select_slug(summaries: list[ProcedureSummary]) -> str:
    titles = {p.slug: f"{title_in(p.title, p.translations, 'en')} ({p.slug})" for p in summaries}
    return str(
        st.selectbox("Procedure", list(titles), format_func=titles.__getitem__, key=_SLUG_KEY)
    )


def _reader(admin: bool) -> None:
    service = _service()
    if service is None:
        return
    summaries = _load_summaries(service)
    if summaries is None:
        return
    slug: str | None = None
    if summaries:
        _show_table(summaries)
        slug = _select_slug(summaries)
        _show_detail(service, slug)
    else:
        st.caption(_EMPTY)
    if not admin:
        return
    result: ImportResult | None = st.session_state.pop(_FLASH_KEY, None)
    if result is not None:
        _show_result(result)
    approved: str | None = st.session_state.pop(_APPROVED_KEY, None)
    if approved is not None:
        st.success(approved)
    if slug is not None:
        _show_history(slug)
    # Kept after the message: a choice in the history reruns the page.
    uploaded: str | None = st.session_state.get(_UPLOADED_KEY)
    if uploaded is not None and uploaded != slug:
        _show_other_history(uploaded)
    _show_drafts(service, uploaded)
    _upload_form()


user = get_current_user()
if user is None:
    st.stop()
st.title("Procedures")
st.caption(PROCEDURE_DRAFT_NOTICE)
_reader(is_admin(user["role"]))
