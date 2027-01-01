"""Sejm ELI act markup: heading lines, table cells and footnotes.

The markup is cut down from the HTML of DU/2010/1700.
"""

from agents.fetch.formats.text import HtmlParser

_TOOLTIP = (
    '<A class="gloss-link tooltip" href="#gloss-0:1:"><sup>1)</sup>'
    '<span class="tooltip-text"><span class="pro-gloss-inner">Przypis o dyrektywach:</span>'
    '<div class="unit"><h3>1)</h3><span>dyrektywy <span class="xHidden">'
    '(<A HREF="x">Dz. Urz. WE L 359</A>)</span>;</span></div></span></A>'
)
_GLOSSES = (
    '<div class="gloss-section"><DIV CLASS="gloss" ID="gloss-0:1:"><div>1)</div>'
    "<div><span>Przypis o dyrektywach.</span></div></DIV></div>"
)


def _parse(body: str) -> str:
    return HtmlParser().parse(f"<html><body>{body}</body></html>".encode())


def test_heading_spans_are_not_glued() -> None:
    body = (
        '<h1><span class="head-type">Ustawa</span><span class="head-date">z dnia 3 grudnia'
        ' 2010&nbsp;r.</span><span class="head-title">o wdrożeniu przepisów</span></h1>'
    )
    assert _parse(body) == "Ustawa\nz dnia 3 grudnia 2010 r.\no wdrożeniu przepisów"


def test_footnote_text_is_out_of_the_sentence_and_listed_at_the_end() -> None:
    body = f"<p>traktowania {_TOOLTIP}</p><p>Art. 1. Ustawa określa.</p>{_GLOSSES}"
    assert _parse(body) == (
        "traktowania [1)]\nArt. 1. Ustawa określa.\nPrzypisy\n1)\nPrzypis o dyrektywach."
    )


def test_marker_inside_a_sentence_keeps_the_words_around_it() -> None:
    text = _parse(f"<p>w ustawie{_TOOLTIP} wprowadza się</p>{_GLOSSES}")
    assert text.startswith("w ustawie[1)] wprowadza się\nPrzypisy\n")


def test_unclosed_tooltip_loses_no_text() -> None:
    body = (
        '<p>a <a class="gloss-link tooltip"><sup>1)</sup><span class="tooltip-text">x</p>'
        "<p>Art. 2.</p>"
    )
    assert "Art. 2." in _parse(body)


def test_table_cells_are_separated() -> None:
    body = "<table><tr><td>Stawka</td><th>Podatek</th></tr></table>"
    assert _parse(body) == "Stawka Podatek"


def test_other_pages_keep_their_tooltips() -> None:
    body = '<p>word <span class="tooltip-text">help</span></p>'
    assert _parse(body) == "word help"


def test_rest_of_a_footnote_list_outside_its_tooltip_is_left_out() -> None:
    # The API closes the tooltip early; the other list items land in a part heading.
    stray = (
        '<h2 class="part"><span>Treść ustawy</span></div>'
        '<div class="unit unit_none pro-gloss-inner"><h3>2)</h3><div>dyrektywy drugiej;</div>'
        "</div></span></A></div></h2><p>Art. 1.</p>"
    )
    assert _parse(stray + _GLOSSES) == (
        "Treść ustawy\nArt. 1.\nPrzypisy\n1)\nPrzypis o dyrektywach."
    )


def test_page_without_a_footnote_list_keeps_its_footnote_text() -> None:
    assert "Przypis o dyrektywach:" in _parse(f"<p>traktowania {_TOOLTIP}</p>")
    assert "x" in _parse('<div class="pro-gloss-inner">x</div>')
