"""The wording of an article as a reader sees it."""

from __future__ import annotations

from core.law_versions.html import parse_act
from core.law_versions.replay import wording_key


def _div(kind: str, data_id: str, body: str) -> str:
    return (
        f'<div class="unit unit_{kind}" data-id="{data_id}"><h3>x</h3>'
        f'<div class="unit-inner">{body}</div></div>'
    )


def _text(body: str) -> str:
    return parse_act(_div("arti", "arti_1", body))[0].full_text()


def test_units_have_polish_labels() -> None:
    body = _div("para", "para_1", "A") + _div(
        "pass",
        "pass_2",
        "B" + _div("pint", "pint_2_1", "C" + _div("lett", "lett_a", "D")),
    )

    assert _text(body) == "§ 1: A\nust. 2: B\npkt 2¹: C\nlit. a: D"


def test_superscripts_in_the_text() -> None:
    assert _text("<div>w art. 6b<sup>3</sup> ust. 4</div>") == "w art. 6b³ ust. 4"


def test_the_first_paragraph_number_does_not_count() -> None:
    assert wording_key("§ 1: A") == wording_key("ust. 1: A") == "A"
    assert wording_key("§ 11: A") == "§ 11: A"


# As the income tax act prints art. 27: a stray row around a layout table around the scale.
SCALE = """<div>według skali:</div>
<TR><TD COLSPAN="2"><DIV><TABLE BORDER="0"><TR><TD><BR></TD></TR><TR><TD>
<TABLE BORDER="1"><COLGROUP><COL></COLGROUP><TBODY>
<TR><TD></TD><TD COLSPAN="2"><DIV>Podstawa</DIV></TD><TD ROWSPAN="2"><DIV>Podatek</DIV></TD></TR>
<TR><TD></TD><TD><DIV>ponad</DIV></TD><TD><DIV>do</DIV></TD></TR>
<TR><TD></TD><TD>&nbsp;</TD><TD><DIV>120&nbsp;000</DIV></TD><TD><DIV>12%</DIV></TD></TR>
<TR><TD></TD><TD><DIV>120&nbsp;000</DIV></TD><TD></TD><TD><DIV>32%</DIV></TD></TR>
</TBODY></TABLE></TD></TR></TABLE></DIV></TD></TR>
<div>2. Dalej.</div>"""


def test_a_table_keeps_its_rows_and_columns() -> None:
    assert _text(SCALE) == (
        "według skali:\n"
        "| Podstawa | - | Podatek |\n"
        "| ponad | do | - |\n"
        "| - | 120 000 | 12% |\n"
        "| 120 000 | - | 32% |\n"
        "2. Dalej."
    )


def test_formulas_are_plain_text() -> None:
    body = (
        "<div>według wzoru:</div>"
        r'<div class="tex"> \( {{(a + b)*1,3} \over {a + b + c + d}} \) </div>'
        "<div>w którym:</div>"
        r'<div class="tex">\( (b + c + d) \times 20\% \)</div>'
    )

    assert _text(body) == (
        "według wzoru:\n((a + b)*1,3) / (a + b + c + d)\nw którym:\n(b + c + d) × 20%"  # noqa: RUF001
    )
