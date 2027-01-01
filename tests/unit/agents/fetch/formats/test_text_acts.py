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
_LIST = "Przypisy\n1)\nPrzypis o dyrektywach:\n1)\ndyrektywy (Dz. Urz. WE L 359);"
_GLOSSES = (
    '<div class="gloss-section"><DIV CLASS="gloss" ID="gloss-0:1:"><div>1)</div>'
    "<div><span>Przypis o dyrektywach:</span><div><h3>1)</h3>"
    "<span>dyrektywy (Dz. Urz. WE L 359);</span></div></div></DIV></div>"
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
    assert _parse(body) == f"traktowania [1)]\nArt. 1. Ustawa określa.\n{_LIST}"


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
        '<div class="unit unit_none pro-gloss-inner"><h3>1)</h3>'
        "<span>dyrektywy (Dz. Urz. WE L 359);</span>"
        "</div></span></A></div></h2><p>Art. 1.</p>"
    )
    assert _parse(stray + _GLOSSES) == f"Treść ustawy\nArt. 1.\n{_LIST}"


def test_page_without_a_footnote_list_keeps_its_footnote_text() -> None:
    assert "Przypis o dyrektywach:" in _parse(f"<p>traktowania {_TOOLTIP}</p>")
    assert "x" in _parse('<div class="pro-gloss-inner">x</div>')


_MARKED = '<a class="gloss-link"><sup>1)</sup><span class="tooltip-text">'


def test_stray_end_tag_cannot_swallow_law_text() -> None:
    body = f"<p>A {_MARKED}<span>x</span></a> B</p><p>Art. 2. LAW <span>k</span></span> Art. 3.</p>"
    text = _parse(body + _GLOSSES)
    assert "B" in text
    assert "Art. 2. LAW" in text


def test_unclosed_list_block_cannot_swallow_law_text() -> None:
    body = '<div><div class="pro-gloss-inner">x<p>Art. 5. LAW</p></div><p>Art. 6</p>'
    assert "Art. 5. LAW" in _parse(body + _GLOSSES)


def test_the_only_copy_of_a_footnote_stays() -> None:
    body = f"<!-- gloss-section --><p>A {_MARKED}only copy</span></a> B</p>"
    assert "only copy" in _parse(body)


def test_empty_footnote_list_gets_no_heading() -> None:
    body = '<div class="gloss-section">\n </div><p>Załącznik</p>'
    assert _parse(body) == "Załącznik"


def test_text_after_a_footnote_list_is_not_part_of_it() -> None:
    stray = '<div class="pro-gloss-inner"><div>Przypis o dyrektywach:</div></div>'
    assert _parse(f"{_GLOSSES}<p>Art. 7.</p>{stray}") == f"{_LIST}\nArt. 7."


def test_only_a_footnote_marker_is_written_in_brackets() -> None:
    assert _parse("<p>100 m<sup>2</sup></p>") == "100 m2"
    assert _parse('<p><a href="x">m<sup>2</sup></a></p>') == "m2"
    assert _parse('<p><span class="gloss-link">m<sup>2</sup></span></p>') == "m2"
    assert _parse(f"<p>a{_TOOLTIP} 5 m<sup>2</sup></p>{_GLOSSES}").startswith("a[1)] 5 m2\n")


def test_only_the_tooltip_of_a_marker_is_left_out() -> None:
    body = '<p><span class="tooltip-text">help</span></p>'
    listed = '<div class="gloss-section">help</div>'
    assert _parse(body + listed) == "help\nPrzypisy\nhelp"


def test_footnote_list_heading_waits_past_an_empty_block() -> None:
    body = '<div class="gloss-section"><div> </div>note</div>'
    assert _parse(body) == "Przypisy\nnote"
