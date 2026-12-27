"""build_law with an invented law: two consolidated texts and three amending acts."""

from datetime import date
from typing import Any

from core.law_versions.build import StartBasis, Status
from core.law_versions.html import Unit, parse_act
from core.law_versions.update import build_law

LAW, FIRST, SECOND = "DU/2000/1", "DU/2022/1", "DU/2023/1"
TITLE = "Ustawa z dnia 1 marca 2000 r. - Kodeks testowy."
PREFIX = "W ustawie z dnia 1 marca 2000 r. - Kodeks testowy"


def _unit(kind: str, number: str, text: str = "", inner: str = "") -> str:
    return (
        f'<div class="unit unit_{kind}" data-id="{kind}_{number}"><h3>{number}.</h3>'
        f'<div class="unit-inner"><div data-template="xText">{text}</div>{inner}</div></div>'
    )


def _act(article: str, text: str, day: str) -> list[Unit]:
    quote = (
        '<div class="cite-box"><div class="qmark-opn">„</div><div class="cite-body">'
        f'{_unit("arti", article, text)}</div><div class="qmark-cls">”</div></div>'
    )
    point = _unit("pint", "1", f"art. {article} otrzymuje brzmienie:", quote)
    return parse_act(
        _unit("arti", "1", f"{PREFIX} (Dz. U. z 2000 r. poz. 1) wprowadza się zmiany:", point)
        + _unit("arti", "2", f"Ustawa wchodzi w życie z dniem {day}.")
    )


class Source:
    def __init__(self, unread: bool = False) -> None:
        self.unread = unread
        texts = {
            FIRST: [("1", "Stary."), ("2", "Stały.")],
            SECOND: [("1", "Nowy."), ("2", "Stały.")],
        }
        self.texts = {
            act: parse_act("".join(_unit("arti", n, t) for n, t in units))
            for act, units in texts.items()
        }
        self.texts["DU/2022/5"] = _act("1", "Nowy.", "1 marca 2022 r")
        self.texts["DU/2023/5"] = _act("2", "Zmieniony.", "1 września 2023 r")

    def meta(self, act: str) -> dict[str, Any]:
        if act == LAW:
            amending = [
                {"id": "DU/2022/5", "date": "2022-03-01"},
                {"id": "DU/2023/5", "date": "2023-09-01"},
            ]
            if self.unread:
                amending.append({"id": "DU/2023/9", "date": "2024-01-01"})
            return {
                "title": TITLE,
                "references": {
                    "Akty zmieniające": amending,
                    "Inf. o tekście jednolitym": [{"id": SECOND}],
                },
            }
        return {
            "textHTML": act in self.texts,
            "legalStatusDate": {FIRST: "2022-01-01", SECOND: "2023-01-01"}.get(act),
            "promulgation": {"DU/2022/5": "2022-02-01", "DU/2023/5": "2023-06-01"}.get(
                act, "2023-07-01"
            ),
        }

    def units(self, act: str) -> list[Unit]:
        return self.texts[act]


def _rows(source: Source, article: str) -> tuple[list[tuple[Any, ...]], date]:
    built = build_law(source, LAW, FIRST, date(2024, 6, 1))
    rows = [
        (r.position, r.valid_from, r.valid_to, r.text, r.status, r.start_basis)
        for r in built.versions
        if r.article == article
    ]
    return rows, built.known_until


def test_periods_join_and_the_tail_is_not_verified() -> None:
    start, first_change, second_change = date(2022, 1, 1), date(2022, 3, 1), date(2023, 9, 1)

    one, known_until = _rows(Source(), "1")
    two, _ = _rows(Source(), "2")

    assert known_until == date(2024, 6, 1)
    assert [r[:4] for r in one] == [
        (0, start, first_change, "Stary."),
        (1, first_change, None, "Nowy."),
    ]
    assert [r[5] for r in one] == [StartBasis.UNKNOWN, StartBasis.CHECKED]
    assert two == [
        (0, start, second_change, "Stały.", Status.VERIFIED, StartBasis.UNKNOWN),
        (1, second_change, None, "Zmieniony.", Status.UNVERIFIED, StartBasis.CHECKED),
    ]


def test_an_act_that_cannot_be_read_ends_what_is_known() -> None:
    _, known_until = _rows(Source(unread=True), "1")

    assert known_until == date(2023, 12, 31)
