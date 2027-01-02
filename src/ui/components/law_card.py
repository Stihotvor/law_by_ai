"""The article card of the law pages: details, actions, history window and link window.

Law titles and article texts can hold markup, so they are shown with ``st.text``. The log
holds class names only.
"""

from __future__ import annotations

import logging
from datetime import date, timedelta
from urllib.parse import urlencode, urljoin

import streamlit as st

from agents.law_versions.answer import Linked
from core.law_names import short_name
from core.law_versions.build import ArticleVersion, StartBasis, Status, next_start
from core.law_versions.search import InForce, LawHit
from core.textdiff import compare_lines
from ui.components import auth
from ui.components.comparison import show_comparison
from ui.components.law_source import ACTS, LINK_PARAMS, official, set_by

_log = logging.getLogger(__name__)

UNAVAILABLE = "The law texts cannot be searched now. Try again later."
TRANSITIONAL = "Transitional provisions can make another wording apply."
# A build is saved before it is indexed, so a listed law can be missing from the search.
PARTLY = (
    "A loaded law can be missing from the search, in part or in full, "
    "while its index is not finished."
)
_STARTS = "The history starts at the first loaded text. Earlier wordings are not shown."
_DOUBT = "A wording needs a check, so changes can be missing here and dates can be wrong."
_NO_HISTORY = "No wording of this article is stored."
_LOADED = "From a loaded text"
_ABSENT_CAPTION = "No wording"
_UNCHANGED = "The text is the same as in the wording before."
_RECORDED = "Difference between the recorded texts. It does not show one amendment or its date."
NO_TEXT = "No text is recorded."
ABSENT = "The article was not in the law then, as far as the loaded texts show."
STATUS_TEXT = {
    Status.UNVERIFIED: "Not yet confirmed by a consolidated text.",
    Status.REVIEW: "This wording is not certain and needs a check.",
}


def _since(version: ArticleVersion) -> str:
    if version.start_basis == StartBasis.UNKNOWN:
        return f"already on {version.valid_from}"
    return f"from {version.valid_from}"


def _until(version: ArticleVersion) -> str:
    # valid_to is the first day of the next wording.
    return f" to {version.valid_to - timedelta(days=1)}" if version.valid_to else ""


def _end_note(version: ArticleVersion, following: StartBasis | None) -> str:
    """Why the card or the history gives no end date; empty when the end date holds.

    ``following`` is ``next_start`` of the wording. When the next start is not known, its
    day is the day of a consolidated text, not the day of the change.
    """
    if version.valid_to is None:
        return ""
    if following is None:
        return (
            f"The text of {version.valid_to} does not have this article. "
            "The real end date is not known."
        )
    if following is StartBasis.UNKNOWN:
        return (
            f"The next wording was found in the text of {version.valid_to}. "
            "The real date of the change is not known."
        )
    return ""


def detail_lines(hit: LawHit | InForce) -> list[str]:
    """The law, the article and its place, and the dates of this wording."""
    version = hit.version
    note = _end_note(version, hit.next_start)
    name = short_name(hit.law_key, version.law_title)
    lines = [
        name,
        version.law_title if version.law_title != name else "",
        f"Art. {version.article}, {hit.law_key}",
        version.location,
        f"In force {_since(version)}{'' if note else _until(version)}",
        note,
        set_by(version),
    ]
    return [line for line in lines if line]


def _details(hit: LawHit | InForce) -> None:
    for line in detail_lines(hit):
        st.text(line)
    if hit.version.status in STATUS_TEXT:
        st.warning(STATUS_TEXT[hit.version.status])


def _wording(
    before: ArticleVersion | None, version: ArticleVersion, after: ArticleVersion | None
) -> None:
    """One wording of the history, with what changed since the one before it."""
    gap = before is not None and before.valid_to != version.valid_from
    if before is not None and gap and before.valid_to is not None:
        last = version.valid_from - timedelta(days=1)
        st.text(f"No wording is recorded from {before.valid_to} to {last}.")
    note = _end_note(version, next_start(version, after))
    absent = version.text is None
    period = f"{_since(version)}{'' if note else _until(version)}"
    st.subheader(f"{'No wording' if absent else 'In force'} {period}", anchor=False)
    if note:
        st.text(note)
    if version.status in STATUS_TEXT:
        st.warning(STATUS_TEXT[version.status])
    if absent:
        st.text(NO_TEXT if version.status == Status.REVIEW else ABSENT)
    else:
        if by := set_by(version):
            st.text(by)
        _changes(None if gap else before, version)


def _changes(before: ArticleVersion | None, version: ArticleVersion) -> None:
    """The changes since the neighbour before inside the text, else the full text."""
    text = version.text or ""
    if before is None or before.text is None:
        st.text(text)
        return
    if before.text.splitlines() == text.splitlines():
        st.text(_UNCHANGED)
    else:
        if version.start_basis == StartBasis.UNKNOWN:
            st.text(_RECORDED)
        show_comparison(
            [compare_lines(before.text.splitlines(), text.splitlines())],
            labels=("Before", _since(version).capitalize()),
            key=f"law_side:{version.article}:{version.valid_from}",
            fold=True,
        )
    with st.expander("Full text"):
        st.text(text)


def _caption(version: ArticleVersion) -> str:
    """Where a wording of the list comes from."""
    if version.text is None:
        return _ABSENT_CAPTION
    return set_by(version) or _LOADED


@st.dialog("History", width="large")
def history_dialog(law_key: str, article: str) -> None:
    try:
        history = auth.get_store().law_version_store().history(law_key, article)
    except Exception as exc:
        _log.error("article history unreadable: %s", type(exc).__name__)
        st.error(UNAVAILABLE)
        return
    if not history:
        st.text(_NO_HISTORY)
        return
    versions = [item.version for item in history]
    title = versions[-1].law_title
    st.text(short_name(law_key, title))
    if title and title != short_name(law_key, title):
        st.text(title)
    st.text(f"Art. {article}, {law_key}")
    st.text(f"Amendments included up to {history[0].known_until}")
    st.text(_STARTS)
    if any(v.status == Status.REVIEW for v in versions):
        st.warning(_DOUBT)
    neighbours = list(zip([None, *versions], versions, [*versions[1:], None], strict=False))
    if len(neighbours) == 1:
        _wording(*neighbours[0])
        return
    wordings, chosen = st.columns([1, 3])
    with wordings:
        # Newest first, and the newest is shown when the window opens.
        at = st.radio(
            "Wordings",
            range(len(versions) - 1, -1, -1),
            format_func=lambda i: _since(versions[i]).capitalize(),
            captions=[_caption(v) for v in reversed(versions)],
            key=f"law_wording:{law_key}:{article}",
        )
    with chosen:
        _wording(*neighbours[at])


def _address(law_key: str, article: str, on: date) -> str:
    """The address that opens this article as it read on *on*; the question is not in it."""
    query = urlencode(dict(zip(LINK_PARAMS, (law_key, article, on.isoformat()), strict=True)))
    url = st.context.url or ""
    # The card shows on Ask too, and only the law page reads these parameters.
    if url:
        url = urljoin(url.rstrip("/"), "law")
    return f"{url}?{query}"


@st.dialog("Link to this article", width="large")
def _link(law_key: str, article: str, on: date) -> None:
    st.text("Copy this address to share or bookmark the article as it read on that day.")
    st.code(_address(law_key, article, on), language=None, wrap_lines=True)


def _actions(hit: LawHit | InForce, on: date, act: str, prefix: str) -> None:
    """Buttons for the frequent actions of a card, links for the rare ones."""
    article = hit.version.article
    key = f"{prefix}{hit.law_key}:{article}"
    with st.container(horizontal=True):
        if st.button("Show history", key=f"law_history:{key}", icon=":material/history:"):
            # A window that opens again starts at the newest wording.
            st.session_state.pop(f"law_wording:{hit.law_key}:{article}", None)
            history_dialog(hit.law_key, article)
        if act:
            st.link_button(
                "Open official text (Sejm)",
                f"{ACTS}{act}/text.html",
                icon=":material/account_balance:",
            )
        st.link_button(
            "Open in new tab",
            _address(hit.law_key, article, on),
            type="tertiary",
            icon=":material/open_in_new:",
        )
        if st.button(
            "Copy address", key=f"law_link:{key}", type="tertiary", icon=":material/link:"
        ):
            _link(hit.law_key, article, on)
        if act:
            st.link_button(
                "Open PDF",
                f"{ACTS}{act}/text.pdf",
                type="tertiary",
                icon=":material/picture_as_pdf:",
            )


def scope_lines(on: date, laws: list[tuple[str, str]], left_out: list[str]) -> list[str]:
    """The day asked about and what was searched for it."""
    names = "; ".join(short_name(key, title) for key, title in laws)
    lines = [f"The law as it read on {on}.", f"Searched only: {names}. Other laws may apply."]
    if left_out:
        lines.append(f"Not searched for this date: {'; '.join(left_out)}.")
    return [*lines, PARTLY]


def referred(item: Linked) -> str:
    return f"Referred to by Art. {item.via_article}, {item.via_law}"


def card_body(hit: LawHit | InForce, on: date, via: str = "", prefix: str = "") -> None:
    """The card without its border: details, text, actions and what the text is."""
    _details(hit)
    if via:
        st.text(via)
    st.text(hit.version.text or "")
    act, what = official(hit)
    _actions(hit, on, act, prefix)
    st.caption(what)


def show_card(hit: LawHit | InForce, on: date, via: str = "", prefix: str = "") -> None:
    """One article card; *prefix* keeps the button keys of two places apart."""
    with st.container(border=True):
        card_body(hit, on, via, prefix)


def status_mark(version: ArticleVersion) -> str:
    """The warning of an uncertain wording in a few words, for a folded label."""
    if version.status == Status.REVIEW:
        return "needs a check"
    return "not yet confirmed" if version.status == Status.UNVERIFIED else ""
