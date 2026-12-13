"""Citation component: the source link rule and text-only quote display."""

from __future__ import annotations

from streamlit.testing.v1 import AppTest

from ui.components.citations import PROCEDURE_DRAFT_NOTICE

_SCRIPT = """
import sys
sys.path.insert(0, {src!r})
from core.citations import Citation
from ui.components.citations import show_citation

show_citation(Citation(source_url={url!r}, quote={quote!r}, confidence=0.9, **{labels!r}))
"""


def _run(url: str = "https://example.org/a", quote: str = "q", **labels: str) -> AppTest:
    from pathlib import Path

    src = str(Path(__file__).resolve().parents[3] / "src")
    at = AppTest.from_string(_SCRIPT.format(src=src, url=url, quote=quote, labels=labels))
    at.run()
    assert not at.exception
    return at


def _texts(at: AppTest) -> list[str]:
    return [t.value for t in at.text]


def test_https_url_is_a_link() -> None:
    at = _run(url="https://example.org/a")
    assert [m.value for m in at.markdown] == ["[Source](https://example.org/a)"]


def test_http_url_is_plain_text() -> None:
    at = _run(url="http://example.org/a")
    assert "Source: http://example.org/a" in _texts(at)
    assert not at.markdown


def test_javascript_url_is_plain_text() -> None:
    at = _run(url="javascript:alert(1)")
    assert "Source: javascript:alert(1)" in _texts(at)
    assert not at.markdown


def test_markdown_in_quote_shows_as_text() -> None:
    at = _run(quote="**bold** [x](http://e.org)")
    assert "**bold** [x](http://e.org)" in _texts(at)
    assert all("bold" not in m.value for m in at.markdown)


def test_html_in_quote_shows_as_text() -> None:
    at = _run(quote="**bold** <b>x</b>")
    assert "**bold** <b>x</b>" in _texts(at)
    assert all("<b>" not in m.value for m in at.markdown)


def test_unset_labels_are_not_shown() -> None:
    at = _run(quote="Q", law="Act 1")
    assert _texts(at)[:2] == ["Q", "Act 1"]
    assert len(at.text) == 2


def test_notice_text_is_unchanged() -> None:
    assert PROCEDURE_DRAFT_NOTICE == (
        "These procedures were drafted by an AI and wait for the owner review. "
        "Verify with the office before you act."
    )
