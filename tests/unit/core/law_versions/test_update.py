"""build_law with an invented law: two consolidated texts and three amending acts."""

from dataclasses import replace
from datetime import date
from typing import Any

from core.law_versions.amendments import Kind, operations
from core.law_versions.build import ArticleVersion, StartBasis, Status, build_versions
from core.law_versions.html import Unit, parse_act
from core.law_versions.replay import articles_of, replay
from core.law_versions.update import _join, build_law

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
        self.extra: list[dict[str, str]] = []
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
            amending.extend(self.extra)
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


def test_an_amendment_the_parser_does_not_recognize_is_unread() -> None:
    source = Source(unread=True)
    source.texts["DU/2023/9"] = parse_act(_unit("arti", "1", "W Kodeksie zmienia się coś."))

    _, known_until = _rows(source, "1")

    assert known_until == date(2023, 12, 31)


def _row(valid_from: date, text: str, status: Status = Status.VERIFIED) -> ArticleVersion:
    return ArticleVersion("1", 0, valid_from, None, text, status)


def test_a_join_leaves_no_empty_interval_and_keeps_the_doubt() -> None:
    at = date(2023, 1, 1)

    rows = _join([_row(at, "a", Status.REVIEW)], [_row(at, "b")], at)

    assert [(r.text, r.status) for r in rows] == [("b", Status.REVIEW)]


def test_a_later_join_does_not_reopen_a_closed_article() -> None:
    first, second = date(2023, 1, 1), date(2024, 1, 1)
    closed = _join([_row(date(2022, 1, 1), "a")], [], first)

    assert [r.valid_to for r in _join(closed, [], second)] == [first]
    assert [(r.valid_from, r.valid_to) for r in _join(closed, [_row(second, "a")], second)] == [
        (date(2022, 1, 1), first),
        (second, None),
    ]


def test_an_old_act_still_brings_its_late_provision() -> None:
    source = Source()
    source.texts["DU/2019/1"] = _act("2", "Spóźniony.", "1 września 2023 r")
    source.extra = [{"id": "DU/2019/1", "date": "2019-01-01"}]

    rows, _ = _rows(source, "2")

    assert "Spóźniony." in [r[3] for r in rows]


def test_a_first_wording_with_a_part_taken_out_is_not_verified() -> None:
    ops = operations(_act("2", "Przyszły.", "1 marca 2023 r"), TITLE, date(2022, 6, 1))
    base = articles_of(parse_act(_unit("arti", "1", "Stały.")))
    insert = replace(ops[0], kind=Kind.INSERT)

    result = replay({**base, "2": insert.units[0]}, [insert], date(2023, 1, 1), date(2023, 12, 31))
    rows = build_versions(LAW, result, date(2023, 1, 1), None)

    assert next(r.status for r in rows if r.article == "2") is Status.UNVERIFIED


def test_a_wording_that_neither_text_prints_is_not_verified() -> None:
    source = Source()
    # Both texts already print the article that an act adds after them.
    for act in (FIRST, SECOND):
        source.texts[act] = parse_act(
            _unit("arti", "1", "", _unit("para", "1", "A.") + _unit("para", "2", "B."))
        )
    point = _unit(
        "pint",
        "1",
        "w art. 1 dodaje się § 2 w brzmieniu:",
        '<div class="cite-box"><div class="qmark-opn">„</div><div class="cite-body">'
        f'{_unit("para", "2", "B.")}</div><div class="qmark-cls">”</div></div>',
    )
    source.texts["DU/2022/5"] = parse_act(
        _unit("arti", "1", f"{PREFIX} (Dz. U. z 2000 r. poz. 1) wprowadza się zmiany:", point)
        + _unit("arti", "2", "Ustawa wchodzi w życie z dniem 1 marca 2023 r.")
    )
    source.texts["DU/2023/5"] = _act("9", "x", "1 września 2023 r")

    rows, _ = _rows(source, "1")

    assert rows[0][4] is Status.UNVERIFIED


def test_an_unread_act_between_two_texts_keeps_coverage_and_puts_differences_in_review() -> None:
    source = Source()
    source.extra = [{"id": "DU/2022/9", "date": "2022-06-01"}]
    source.texts[SECOND] = parse_act(
        _unit("arti", "1", "Nowy.") + _unit("arti", "2", "Inny z nieczytelnej ustawy.")
    )

    one, known_until = _rows(source, "1")
    two, _ = _rows(source, "2")

    assert known_until == date(2024, 6, 1)
    assert Status.REVIEW not in [r[4] for r in one]
    assert two[0][4] is Status.REVIEW


def _chapter(inner: str) -> str:
    return (
        '<div class="unit unit_titl" data-id="titl_I"><h3><p>Tytuł I</p>'
        '<p><b>Zasady<a class="gloss-link"><sup>1)</sup></a></b></p></h3>'
        f'<div class="unit-inner">{inner}</div></div>'
    )


def test_each_wording_names_the_law_its_place_and_the_text_that_prints_it() -> None:
    source = Source()
    source.texts[FIRST] = parse_act(
        _chapter(_unit("arti", "1", "Stary.") + _unit("arti", "2", "Stały."))
    )
    source.texts[SECOND] = parse_act(
        _chapter(_unit("arti", "1", "Nowy.") + _unit("arti", "2", "Stały."))
    )

    built = build_law(source, LAW, FIRST, date(2024, 6, 1))

    rows = [(r.article, r.text, r.location, r.printed_in) for r in built.versions]
    assert {r.law_title for r in built.versions} == {TITLE.rstrip(".")}
    assert rows == [
        ("1", "Stary.", "Tytuł I: Zasady", FIRST),
        ("1", "Nowy.", "Tytuł I: Zasady", SECOND),
        ("2", "Stały.", "Tytuł I: Zasady", SECOND),
        ("2", "Zmieniony.", "Tytuł I: Zasady", ""),
    ]


def test_an_old_wording_keeps_the_place_it_had() -> None:
    source = Source()
    for act, title in ((FIRST, "Tytuł I"), (SECOND, "Tytuł II")):
        inner = "".join(_unit("arti", n, u.text) for n, u in articles_of(source.texts[act]).items())
        source.texts[act] = parse_act(_chapter(inner).replace("Tytuł I</p>", f"{title}</p>"))

    built = build_law(source, LAW, FIRST, date(2024, 6, 1))

    places = {(r.article, r.text): r.location for r in built.versions}
    assert places[("1", "Stary.")] == "Tytuł I: Zasady"
    assert places[("1", "Nowy.")] == "Tytuł II: Zasady"
    # The same wording through both texts says where it stood in each.
    assert places[("2", "Stały.")] == (
        "Tytuł I: Zasady; in the text of 2023-01-01: Tytuł II: Zasady"
    )


def test_an_article_moved_out_of_every_heading_has_no_place() -> None:
    source = Source()
    source.texts[FIRST] = parse_act(
        _chapter(_unit("arti", "1", "Stary.") + _unit("arti", "2", "Stały."))
    )

    built = build_law(source, LAW, FIRST, date(2024, 6, 1))

    assert {r.location for r in built.versions if r.text == "Nowy."} == {""}


def test_a_hidden_paragraph_is_no_part_of_a_heading() -> None:
    html = _chapter("").replace("<p>Tytuł I</p>", '<p class="xHidden">Ukryte</p><p>Tytuł I</p>')

    assert parse_act(html)[0].heading == "Tytuł I: Zasady"


def test_a_join_merges_the_reasons_of_one_wording() -> None:
    at = date(2021, 1, 1)
    earlier = replace(_row(date(2020, 1, 1), "same", Status.REVIEW), doubt="one")
    later = replace(_row(at, "same", Status.REVIEW), doubt="two; one")

    assert [row.doubt for row in _join([earlier], [later], at)] == ["one; two"]


def test_a_dropped_doubtful_wording_passes_its_reason_on() -> None:
    at = date(2021, 1, 1)
    earlier = replace(_row(at, "a", Status.REVIEW), doubt="one")
    later = replace(_row(at, "b", Status.REVIEW), doubt="two")

    rows = _join([earlier], [later], at)

    assert [(row.status, row.doubt) for row in rows] == [(Status.REVIEW, "one; two")]
