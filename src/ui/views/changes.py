"""Changes page: recent document changes, the versions of one document and a diff, and the
articles of a law that read differently on two days.

Read-only for every role: the page has no write action. Titles, sources and texts can
hold markup, so they are shown as plain text or code, never as markdown. Every failure
shows one fixed text. The log holds class names only. The page never passes a tenant id:
the store reads it from the session context.
"""

from __future__ import annotations

import logging
from datetime import UTC, date, datetime
from typing import Any

import streamlit as st
from redis.exceptions import RedisError

from config.settings import get_settings
from core.document_versions import (
    ChangePage,
    DocumentChange,
    DocumentDiff,
    DocumentVersion,
    VersionNotFoundError,
)
from core.documents import MAX_OFFSET
from core.law_names import short_name
from core.law_versions.build import ArticleVersion, Status
from core.law_versions.compare import (
    ArticleChange,
    ChangeKind,
    Comparison,
    NotCoveredError,
    compare_dates,
)
from core.security.actor_throttle import ActorThrottle
from core.security.rbac import is_admin
from core.security.tenant import get_current_tenant
from core.textdiff import compare_lines, from_unified
from ui.components.area_labels import AREA_LABELS
from ui.components.auth import get_current_user, get_redis, get_store
from ui.components.comparison import show_comparison
from ui.components.no_access import render_no_access

_log = logging.getLogger(__name__)

_PAGE_SIZE = 10
# Longest diff sent to the browser, in characters; the browser colors every line of it.
_MAX_DIFF_CHARS = 100_000
_THROTTLE_PREFIX = "changes:view:"

_CAPTION = "New and updated documents, newest first."
_EMPTY = "No changes yet."
_NO_MATCH = "No changes match these filters."
_ALL = "All"
_UNREADABLE = "Changes cannot be read now."
_THROTTLED = "Too many requests in a short time. Try again later."
_UNAVAILABLE = "Changes unavailable. Try again later."
_NOT_FOUND = "This document or version does not exist any more."
_FIRST_ONLY = "This is the first version. There is no older text to compare."
_SAME = "Select two different versions."
_NO_DIFF = "The texts of these versions are the same."
_SHORTENED = "The difference is too long. Only the first part is shown."

_LAW_CAPTION = (
    "Compares the wording on two days only. A change that was undone in between is not listed."
)
_NO_LAWS = "No law texts with dates are stored yet."
_TWO_DAYS = "Enter the two dates."
_NO_DIFFERENCE = "No certain difference was found between these days."
_GROUPS = {
    ChangeKind.CHANGED: "Changed",
    ChangeKind.ADDED: "Added",
    ChangeKind.REPEALED: "Repealed",
    ChangeKind.REMOVED: "No longer in the text",
    ChangeKind.UNCERTAIN: "Cannot be told",
}
_UNCERTAIN_NOTE = (
    "The stored history does not show whether these articles read differently on the two days."
)
_STATUS = {
    Status.UNVERIFIED: "Not yet confirmed by a consolidated text.",
    Status.REVIEW: "This wording is not certain and needs a check.",
}
_NO_ROW = "No wording is stored for this day."
_NO_TEXT = "No text is recorded."
_NOT_SURE = "These are the recorded texts. They may not be the wording in force on these days."
_TRANSITIONAL = "Transitional provisions can make another wording apply."
# The first day that the date boxes accept, as on Law on a date.
_FIRST_DAY = date(1945, 1, 1)

_PAGE = "changes_page"
_SELECTED = "changes_selected"
_OLD = "changes_old"
_NEW = "changes_new"
_USER = "changes_user"
# The last comparison: (law name, first day, last day, result).
_COMPARED = "changes_compared"
# The filters have their own keys: Streamlit drops a widget value while a document is open.
_SOURCE = "changes_source"
_AREA = "changes_area"
_SOURCE_BOX = "changes_source_box"
_AREA_BOX = "changes_area_box"
_KEYS = (_PAGE, _SELECTED, _OLD, _NEW, _COMPARED, _SOURCE, _AREA, _SOURCE_BOX, _AREA_BOX)


def _init_state(user: dict[str, Any]) -> None:
    if st.session_state.get(_USER) != user["id"]:
        for key in _KEYS:
            st.session_state.pop(key, None)
        st.session_state[_USER] = user["id"]
    st.session_state.setdefault(_PAGE, 0)
    st.session_state.setdefault(_SELECTED, None)
    st.session_state.setdefault(_SOURCE, None)
    st.session_state.setdefault(_AREA, None)


def _stop_with(text: str, exc: Exception) -> None:
    _log.error("changes page failed: %s", type(exc).__name__)
    st.error(text)
    st.stop()


def _check_throttle(actor_id: str) -> None:
    """Limit the reruns of one user: each can start a git process.

    Redis down or a malformed throttle setting (``ValueError``) fails closed.
    """
    try:
        s = get_settings()
        limiter = ActorThrottle(
            get_redis(),
            s.documents_search_throttle_max_hits,
            s.documents_search_throttle_window_s,
            _THROTTLE_PREFIX,
        )
        allowed = limiter.hit(actor_id)
    except (RedisError, ValueError) as exc:
        _stop_with(_UNAVAILABLE, exc)
        raise  # unreachable: st.stop() raises
    if not allowed:
        _log.warning("changes page throttled")
        st.error(_THROTTLED)
        st.stop()


def _stamp(when: datetime) -> str:
    return when.astimezone(UTC).strftime("%Y-%m-%d %H:%M UTC")


def _badge(is_new: bool) -> None:
    if is_new:
        st.badge("New", color="green")
    else:
        st.badge("Updated", color="blue")


def _open(change: DocumentChange) -> None:
    st.session_state[_SELECTED] = {"id": change.document_id, "title": change.title}
    st.session_state[_NEW] = change.number
    st.session_state[_OLD] = max(change.number - 1, 1)


def _show_change(change: DocumentChange) -> None:
    badge, text, action = st.columns([2, 7, 2])
    with badge:
        _badge(change.is_new)
    text.text(change.title)
    scope = "Shared" if change.shared else "Tenant"
    text.text(f"Version {change.number} | {_stamp(change.created_at)} | {change.source} | {scope}")
    action.button(
        "Open",
        key=f"changes_open_{change.document_id}_{change.number}",
        on_click=_open,
        args=(change,),
    )


def _turn(step: int) -> None:
    st.session_state[_PAGE] += step


def _choose(key: str, box: str) -> None:
    st.session_state[key] = st.session_state[box]
    st.session_state[_PAGE] = 0


def _filter_box(label: str, key: str, box: str, names: dict[str, str]) -> None:
    options: list[str | None] = [None, *names]
    st.selectbox(
        label,
        options,
        index=options.index(st.session_state[key]),
        format_func=lambda value: _ALL if value is None else names[value],
        key=box,
        on_change=_choose,
        args=(key, box),
    )


def _show_filters(sources: list[str]) -> None:
    if st.session_state[_SOURCE] not in (None, *sources):
        st.session_state[_SOURCE] = None
        st.session_state[_PAGE] = 0
    source, area = st.columns(2)
    with source:
        _filter_box("Source", _SOURCE, _SOURCE_BOX, {name: name for name in sources})
    with area:
        _filter_box("Area", _AREA, _AREA_BOX, AREA_LABELS)


def _show_list(page: ChangePage) -> None:
    number = st.session_state[_PAGE]
    if not page.rows:
        filtered = st.session_state[_SOURCE] is not None or st.session_state[_AREA] is not None
        st.text(_NO_MATCH if filtered else _EMPTY)
    for change in page.rows:
        _show_change(change)
    if number == 0 and not page.has_more:
        return
    more = page.has_more and (number + 1) * _PAGE_SIZE <= MAX_OFFSET
    newer, older = st.columns(2)
    newer.button("Newer", key="changes_newer", disabled=number == 0, on_click=_turn, args=(-1,))
    older.button("Older", key="changes_older", disabled=not more, on_click=_turn, args=(1,))


def _show_timeline(versions: list[DocumentVersion]) -> None:
    with st.container(height=220 if len(versions) > 4 else "content"):
        for version in versions:
            badge, text = st.columns([2, 9])
            with badge:
                _badge(version.number == 1)
            text.text(f"Version {version.number} | {_stamp(version.created_at)}")


def _show_diff(diff: DocumentDiff) -> None:
    if not diff.text:
        st.text(_NO_DIFF)
        return
    text = diff.text
    if len(text) > _MAX_DIFF_CHARS:
        cut = text[:_MAX_DIFF_CHARS].rpartition("\n")[0]
        # With one huge line, only the hunk header would be left: cut inside the line instead.
        whole = any(line and not line.startswith("@@") for line in cut.split("\n"))
        text = cut if whole else text[:_MAX_DIFF_CHARS]
    show_comparison(
        from_unified(text),
        labels=(f"Version {diff.old.number}", f"Version {diff.new.number}"),
        key="changes_side",
    )
    if diff.truncated or len(text) < len(diff.text):
        st.text(_SHORTENED)


def _compare(
    store: Any, document_id: str, versions: list[DocumentVersion], *, approved_only: bool
) -> None:
    numbers = [version.number for version in versions]
    if len(numbers) == 1:
        st.text(_FIRST_ONLY)
        return
    # The version can be gone from the list since the click: fall back to the newest two.
    for key, fallback in ((_OLD, numbers[1]), (_NEW, numbers[0])):
        if st.session_state.get(key) not in numbers:
            st.session_state[key] = fallback
    left, right = st.columns(2)
    old = left.selectbox("From version", numbers, key=_OLD)
    new = right.selectbox("To version", numbers, key=_NEW)
    if old == new:
        st.text(_FIRST_ONLY if new == 1 else _SAME)
        return
    _show_diff(store.diff(document_id, old, new, approved_only=approved_only))


def _close() -> None:
    st.session_state[_SELECTED] = None


def _show_document(store: Any, selected: dict[str, str], *, approved_only: bool) -> None:
    st.button("Go back to list", key="changes_back", type="tertiary", on_click=_close)
    try:
        versions = store.list_versions(selected["id"], approved_only=approved_only)
        if not versions:
            st.error(_NOT_FOUND)
            return
        # Only now: the title of a document that went back to review is not for a reader.
        st.text(selected["title"])
        st.subheader("Versions")
        _show_timeline(versions)
        st.subheader("Difference")
        _compare(store, selected["id"], versions, approved_only=approved_only)
    except VersionNotFoundError:
        st.error(_NOT_FOUND)


def _day_text(row: ArticleVersion | None) -> str:
    if row is None:
        return ""
    return row.text or ""


def _show_side(row: ArticleVersion | None, day: date) -> None:
    st.text(f"On {day}:")
    if row is None:
        st.text(_NO_ROW)
        return
    if row.status in _STATUS:
        st.warning(_STATUS[row.status])
    if row.source:
        st.text(f"Wording set by {'; '.join(dict.fromkeys(row.source.split('; ')))}")


@st.dialog("Difference", width="large")
def _article(name: str, change: ArticleChange, start: date, end: date) -> None:
    st.text(name)
    st.text(f"Art. {change.article}")
    if change.kind is ChangeKind.UNCERTAIN:
        st.warning(_NOT_SURE)
    st.caption(_TRANSITIONAL)
    _show_side(change.before, start)
    _show_side(change.after, end)
    before, after = _day_text(change.before), _day_text(change.after)
    if before.splitlines() != after.splitlines():
        show_comparison(
            [compare_lines(before.splitlines(), after.splitlines())],
            labels=(f"On {start}", f"On {end}"),
            key=f"changes_side:{change.article}",
            fold=True,
        )
    elif before:
        st.text(before)
    else:
        st.text(_NO_TEXT)


def _show_group(
    name: str, kind: ChangeKind, changes: list[ArticleChange], start: date, end: date
) -> None:
    with st.expander(f"{_GROUPS[kind]} ({len(changes)})", expanded=kind != ChangeKind.UNCERTAIN):
        if kind == ChangeKind.UNCERTAIN:
            st.text(_UNCERTAIN_NOTE)
        for change in changes:
            rows = (change.before, change.after)
            unconfirmed = any(row and row.status is Status.UNVERIFIED for row in rows)
            label = f"Art. {change.article}{' (not yet confirmed)' if unconfirmed else ''}"
            if st.button(label, key=f"changes_article_{change.article}"):
                _article(name, change, start, end)


def _show_comparison(name: str, start: date, end: date, result: Comparison) -> None:
    st.text(name)
    st.text(f"Wording on {start} compared with {end}.")
    groups = {kind: [c for c in result.changes if c.kind is kind] for kind in _GROUPS}
    unknown = len(groups[ChangeKind.UNCERTAIN])
    if unknown == len(result.changes):
        st.text(f"{_NO_DIFFERENCE} Articles that cannot be told: {unknown}.")
    if result.unconfirmed:
        st.text(
            f"Articles not listed that rest on wording not yet confirmed: {result.unconfirmed}."
        )
    for kind, changes in groups.items():
        if changes:
            _show_group(name, kind, changes, start, end)


def _compare_law(store: Any, law_key: str, name: str, start: date, end: date) -> None:
    build = store.build(law_key)
    if build is None:
        st.error(_NO_LAWS)
        return
    try:
        versions, known_until = build
        result = compare_dates(versions, known_until, start, end)
    except NotCoveredError as exc:
        st.error(
            f"Choose two different days from {exc.first_day} to {exc.known_until}, "
            "the earlier one first."
        )
        return
    st.session_state[_COMPARED] = (name, start, end, result)


def _law_changes() -> None:
    st.caption(_LAW_CAPTION)
    store = get_store().law_version_store()
    laws = {key: short_name(key, title) for key, title, _ in store.loaded()}
    if not laws:
        st.caption(_NO_LAWS)
        return
    with st.form("changes_law_form"):
        law_key = st.selectbox("Law", list(laws), format_func=laws.__getitem__)
        first, last = st.columns(2)
        start = first.date_input("From date", value=None, min_value=_FIRST_DAY)
        end = last.date_input("To date", value=None, min_value=_FIRST_DAY)
        at_start, at_end = first.empty(), last.empty()
        submitted = st.form_submit_button("Compare", type="primary")
    if submitted:
        st.session_state.pop(_COMPARED, None)
        if not isinstance(start, date) or not isinstance(end, date):
            (at_start if not isinstance(start, date) else at_end).error(_TWO_DAYS)
            return
        _compare_law(store, law_key, laws[law_key], start, end)
    if compared := st.session_state.get(_COMPARED):
        _show_comparison(*compared)


def _page() -> None:
    user = get_current_user()
    if user is None:
        st.stop()
        return
    if not get_current_tenant():
        render_no_access()
        st.stop()
    _init_state(user)
    st.title("Changes")
    _check_throttle(str(user["id"]))
    documents, law = st.tabs(["Documents", "Law between two dates"])
    with documents:
        st.caption(_CAPTION)
        try:
            store = get_store().version_store()
            selected = st.session_state[_SELECTED]
            approved_only = not is_admin(user["role"])  # a reader sees no text before review
            if selected is None:
                _show_filters(get_store().list_document_sources(approved_only=approved_only))
                offset = st.session_state[_PAGE] * _PAGE_SIZE
                changes = store.list_changes(
                    offset=offset,
                    limit=_PAGE_SIZE,
                    source=st.session_state[_SOURCE],
                    area=st.session_state[_AREA],
                    approved_only=approved_only,
                )
                _show_list(changes)
            else:
                _show_document(store, selected, approved_only=approved_only)
        except Exception as exc:
            _log.error("changes page failed: %s", type(exc).__name__)
            st.error(_UNREADABLE)
    with law:
        try:
            _law_changes()
        except Exception as exc:
            _log.error("law comparison failed: %s", type(exc).__name__)
            st.error(_UNREADABLE)


_page()
