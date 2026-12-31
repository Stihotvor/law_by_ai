"""The article that a search quote comes from."""

from __future__ import annotations

import time

import pytest

from core.search.article_label import article_label

_FILL = "Zdanie przepisu o tym i owym. " * 8  # longer than the chunk overlap


def _text(*parts: str) -> str:
    return "\n".join(parts)


def test_a_quote_names_its_article_and_unit() -> None:
    text = _text("Dział VI", "Przedawnienie", "Art. 117.", _FILL, "Art. 118.", _FILL, "Koniec.")
    assert article_label(text, "Koniec.") == "Art. 118 (Dział VI)"


@pytest.mark.parametrize(
    "quote", ["Tytuł ustawy.", "nieobecny tekst", ""], ids=["before any article", "absent", "empty"]
)
def test_no_article_gives_no_label(quote: str) -> None:
    text = _text("Rozdział 1", "Tytuł ustawy.", _FILL, "Art. 1.", "Treść.")
    assert article_label(text, quote) is None


def test_a_text_without_articles_has_no_label() -> None:
    assert article_label("Zwykły tekst.", "tekst") is None


def test_a_quote_that_runs_on_shows_a_range() -> None:
    text = _text("Art. 5.", "Początek.", _FILL, "Art. 6.", "Dalej.", "Art. 7.", "Koniec.")
    assert article_label(text, text[text.index("Początek.") :]) == "Art. 5-7"


def test_a_heading_at_the_end_of_a_quote_is_not_part_of_the_range() -> None:
    text = _text("Art. 5.", "Początek.", _FILL, "Art. 6.", "Dalej.")
    assert article_label(text, text[text.index("Początek.") : text.index("Dalej.")]) == "Art. 5"


def test_the_first_heading_in_the_shared_characters_wins() -> None:
    text = _text("Art. 1.", _FILL, "Ogon.", "Art. 2.", "Krótki.", "Art. 3.", "Trzeci.")
    assert article_label(text, text[text.index("Ogon.") :]) == "Art. 2-3"


@pytest.mark.parametrize("number", ["23a", "22¹", "22^1"])
def test_numbers_with_a_letter_or_superscript(number: str) -> None:
    assert article_label(f"Art. {number}.\nTreść.", "Treść.") == f"Art. {number}"


def test_quoted_wording_is_not_an_article_of_this_law() -> None:
    text = _text(
        "Art. 31.",
        "Po art. 5 dodaje się: „Art. 5a.",
        "Zwrot „x” oznacza y.",
        "Art. 5b.",
        "Nowy przepis.”.",
        "Koniec zmiany.",
    )
    assert article_label(text, "Koniec zmiany.") == "Art. 31"
    assert article_label(text, "Nowy przepis.") == "Art. 31"


def test_an_unclosed_quotation_mark_hides_nothing() -> None:
    text = _text("Art. 619.", "Stray „ mark.", _FILL, "Art. 620.", "Treść.")
    assert article_label(text, "Treść.") == "Art. 620"


def test_a_number_out_of_order_gives_no_label() -> None:
    # a PDF prints "Art. 22¹" as "Art. 221"
    text = _text(
        "Art. 22.",
        "a",
        _FILL,
        "Art. 221.",
        "Konsument.",
        _FILL,
        "Art. 23.",
        "Dobra.",
        _FILL,
        "Art. 24.",
        "b",
    )
    assert article_label(text, "Konsument.") is None
    assert article_label(text, "Dobra.") == "Art. 23"


@pytest.mark.parametrize(
    "line", ["Dział II - Treść", "Dział spadku może nastąpić", "Część ogólna", "„Dział IX”"]
)
def test_other_lines_are_not_units(line: str) -> None:
    assert article_label(_text(line, "Art. 1.", "Treść."), "Treść.") == "Art. 1"


def test_a_book_with_an_ordinal_is_a_unit() -> None:
    text = _text("Księga pierwsza", "Art. 1.", "Treść.")
    assert article_label(text, "Treść.") == "Art. 1 (Księga pierwsza)"


def test_a_range_over_two_units_names_neither() -> None:
    text = _text("Dział I", "Art. 1.", "Jeden.", _FILL, "Dział II", "Art. 2.", "Dwa.")
    assert article_label(text, text[text.index("Jeden.") :]) == "Art. 1-2"


def test_a_repeated_quote_has_no_label() -> None:
    text = _text("Art. 1.", "To samo.", "Art. 2.", "To samo.")
    assert article_label(text, "To samo.") is None


def test_an_annex_ends_the_last_article() -> None:
    text = _text("Art. 1.", "Treść.", "Załącznik nr 1", "Tabela.")
    assert article_label(text, "Tabela.") is None


def test_an_annex_before_the_first_article_blocks_nothing() -> None:
    text = _text("Załącznik do obwieszczenia", "Art. 1.", "Treść.")
    assert article_label(text, "Treść.") == "Art. 1"


def test_publisher_notes_end_the_last_article() -> None:
    text = _text("Art. 1.", "Treść.", "13)", "Zmiany tekstu jednolitego ogłoszono.")
    assert article_label(text, "ogłoszono.") is None


@pytest.mark.parametrize("close", ["", '".'], ids=["no closing mark", "ascii closing mark"])
def test_new_wording_without_its_closing_mark_is_not_an_article(close: str) -> None:
    text = _text(
        "Art. 29.",
        "a",
        "Art. 30.",
        "b",
        "Art. 31.",
        "dodaje się: „Art. 5a. c",
        "Art. 5b.",
        _FILL,
        f"Nowy przepis.{close}",
        "Art. 32.",
        "x",
    )
    assert article_label(text, "Nowy przepis.") in (None, "Art. 31")


@pytest.mark.parametrize(
    "line", ["Dział II. Umowy", "Rozdział 2. Umowy", "DZIAŁ II PRZEPISY", "Dział II - Umowy"]
)
def test_an_unit_heading_that_is_not_read_hides_the_older_unit(line: str) -> None:
    text = _text("Dział I", "Art. 1.", "x", line, "Art. 2.", "Treść.")
    assert article_label(text, "Treść.") == "Art. 2"


def test_the_sixteenth_chapter_is_a_unit() -> None:
    text = _text("Rozdział szesnasty", "Art. 1.", "Treść.")
    assert article_label(text, "Treść.") == "Art. 1 (Rozdział szesnasty)"


def test_a_long_law_is_labelled_fast() -> None:
    text = "".join(f"Art. {n}.\nPrzepis {n}.\n" for n in range(1, 30_001))
    started = time.monotonic()
    assert article_label(text, "Przepis 30000.") == "Art. 30000"
    assert time.monotonic() - started < 2


@pytest.mark.parametrize(
    ("opening", "closing"), [('"', '"'), ("„", "”")], ids=["ascii marks", "ascii mark inside"]
)
def test_long_new_wording_is_not_an_article(opening: str, closing: str) -> None:
    text = _text(
        "Art. 1.",
        "dodaje się:",
        f'{opening}Art. 5a. Zwrot "x" to y',
        "Art. 5b.",
        _FILL,
        "Nowy przepis.",
        "Art. 5c.",
        f"b{closing}.",
        "Art. 2.",
        "x",
    )
    assert article_label(text, "Nowy przepis.") in (None, "Art. 1")
