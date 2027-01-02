"""Wordings to review (admin): the article wordings that the build could not confirm.

Read only. Stored text is shown as data in a table, never as markdown. A failure shows one
fixed text; the log holds the class name only.
"""

from __future__ import annotations

import logging
from datetime import timedelta
from urllib.parse import urlencode

import streamlit as st

from core.law_names import short_name
from core.law_versions.build import StartBasis
from core.law_versions.search import InForce
from ui.components.auth import get_store, require_admin
from ui.components.law_source import ACTS, FIRST_DAY, LINK_PARAMS, official, set_by

_log = logging.getLogger(__name__)

_UNAVAILABLE = "The law texts cannot be read now. Try again later."
_EMPTY = "No stored wording is marked for review."
_ABOUT = (
    "These wordings are not certain, and their dates can be wrong. A change that could not "
    "be tied to an article is not listed, so this list is not all that can be uncertain."
)
_NOT_RECORDED = "Not recorded until the next update"


def _end(item: InForce) -> str:
    version = item.version
    if version.valid_to is None:
        return ""
    if item.next_start in (None, StartBasis.UNKNOWN):
        return "not known"
    # valid_to is the first day of the next wording.
    return str(version.valid_to - timedelta(days=1))


def _row(item: InForce) -> dict[str, str | None]:
    version = item.version
    act, what = official(item)
    if version.text is None:  # as on Law on a date, no source for a wording with no text
        act, what = "", "No text is stored for this wording."
    start = str(version.valid_from)
    if version.start_basis == StartBasis.UNKNOWN:
        start = f"already on {start}"
    query = urlencode(
        dict(zip(LINK_PARAMS, (item.law_key, version.article, version.valid_from), strict=True))
    )
    return {
        "Law": short_name(item.law_key, version.law_title),
        "Article": version.article,
        "Start": start,
        "End": _end(item),
        "Why": version.doubt or _NOT_RECORDED,
        "Set by": set_by(version).removeprefix("Wording set by "),
        "Official source": f"{ACTS}{act}/text.html" if act else None,
        "The source is": what,
        # Law on a date refuses an earlier day.
        "On that day": f"law?{query}" if version.valid_from >= FIRST_DAY else None,
    }


def _page() -> None:
    require_admin()
    st.title("Wordings to review")
    try:
        items = get_store().law_version_store().under_review()
    except Exception as exc:
        _log.error("wordings to review unreadable: %s", type(exc).__name__)
        st.error(_UNAVAILABLE)
        return
    st.text(_ABOUT)
    if not items:
        st.text(_EMPTY)
        return
    st.text(f"Wordings: {len(items)}")
    st.dataframe(
        [_row(item) for item in items],
        hide_index=True,
        column_config={
            "Official source": st.column_config.LinkColumn(display_text="Open"),
            "On that day": st.column_config.LinkColumn(display_text="Open"),
        },
    )


_page()
