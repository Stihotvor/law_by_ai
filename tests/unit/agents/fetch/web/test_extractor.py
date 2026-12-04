import time
from pathlib import Path

import pytest

from agents.fetch.formats.text import HtmlParser
from agents.fetch.web.extractor import extract

FIXTURES = Path(__file__).resolve().parents[4] / "fixtures" / "web"
LETTERS = "ą ę ł ń ó ś ź ż"


def _load(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def test_title_read() -> None:
    title, _ = extract(_load("utf8.html"), None)
    assert title == "Ustawa"


def test_missing_title() -> None:
    title, _ = extract(_load("no_title.html"), None)
    assert title == ""


def test_navigation_skipped() -> None:
    html = b"<nav>Menu</nav><footer>Stopka</footer><aside>Bok</aside><p>Tresc</p>"
    assert extract(html, "utf-8")[1] == "Tresc"


def test_header_skipped_with_subtree() -> None:
    html = b"<header><h1>Logo</h1><p>x</p></header><p>Tresc</p>"
    assert extract(html, "utf-8")[1] == "Tresc"


def test_title_whitespace_collapsed() -> None:
    title, _ = extract(b"<title>  Ustawa \n  o   prawie </title><p>x</p>", "utf-8")
    assert title == "Ustawa o prawie"


def test_utf8_polish_letters() -> None:
    assert LETTERS in extract(_load("utf8.html"), None)[1]


def test_cp1250_polish_letters() -> None:
    data = _load("cp1250.html")
    assert LETTERS.encode("utf-8") not in data
    assert LETTERS in extract(data, None)[1]


def test_large_page_is_fast() -> None:
    row = b"<p>" + b"Lorem ipsum dolor sit amet " * 20 + b"</p>\n"
    data = b"<html><body>" + row * (1024 * 1024 // len(row) + 1) + b"</body></html>"
    assert len(data) >= 1024 * 1024
    start = time.perf_counter()
    extract(data, "utf-8")
    assert time.perf_counter() - start < 0.2


def test_demo_parser_untouched() -> None:
    assert "Menu" in HtmlParser().parse(b"<nav>Menu</nav>")


def test_unclosed_nav_keeps_the_text() -> None:
    assert extract(b"<nav>menu<p>body", "utf-8")[1] == "menu\nbody"


def test_closed_nav_is_still_dropped_after_fallback_logic() -> None:
    assert extract(b"<nav>menu</nav><p>body", "utf-8")[1] == "body"


def test_svg_title_does_not_become_the_page_title() -> None:
    title, text = extract(b"<svg><title>icon</title></svg><p>body</p>", "utf-8")
    assert title == ""
    assert text == "body"


def test_unclosed_default_skip_tag_keeps_the_text() -> None:
    assert extract(b"<nav>menu<template>hidden<p>body", "utf-8")[1] == "menuhidden\nbody"


@pytest.mark.parametrize("tag", ["nav", "header", "footer", "aside"])
def test_closed_skip_tags_do_not_leak(tag: str) -> None:
    html = f"<{tag}>menu<p>inner</p></{tag}><p>body</p>".encode()
    assert extract(html, "utf-8")[1] == "body"


def test_closed_nav_stays_skipped_next_to_an_unclosed_one() -> None:
    text = extract(b"<nav>menu</nav><nav>unclosed<p>body", "utf-8")[1]
    assert "menu" not in text
    assert "body" in text


def test_closed_header_stays_skipped_next_to_an_unclosed_one() -> None:
    text = extract(b"<header>top</header><p>mid</p><footer>end<p>tail", "utf-8")[1]
    assert text == "mid\nend\ntail"


def test_stray_end_tags_are_harmless() -> None:
    assert extract(b"x</nav><p>y</header>z", "utf-8")[1] == "x\ny\nz"


def test_unclosed_script_hides_only_the_text_up_to_the_next_tag() -> None:
    # "secret" is script text, "menu" is in a closed nav, "body" is page text.
    assert extract(b"<script>secret<nav>menu</nav><p>body", "utf-8")[1] == "body"


def test_unclosed_style_hides_only_the_text_up_to_the_next_tag() -> None:
    assert extract(b"<style>p{color:red}<nav>menu</nav><p>body", "utf-8")[1] == "body"


def test_unclosed_script_text_stops_at_an_end_tag_too() -> None:
    assert extract(b"<p>a</p><script>secret</p>after", "utf-8")[1] == "a\nafter"


@pytest.mark.parametrize("tag", ["script", "style"])
def test_closed_raw_text_tags_are_skipped_and_keep_their_markup_like_text(tag: str) -> None:
    html = f"<p>a</p><{tag}>if (x<y) {{ s='</p>' }}</{tag}><p>b</p>".encode()
    assert extract(html, "utf-8")[1] == "a\nb"


def test_two_unclosed_raw_tags_are_both_recovered() -> None:
    html = b"<script>one<style>two<p>body"
    assert extract(html, "utf-8")[1] == "body"


def test_passes_are_bounded_so_a_page_of_many_unclosed_tags_costs_four_parses() -> None:
    # Each pass frees one more unclosed opener; after four passes the rest ("cde"
    # between the last openers) is kept as text instead of parsing without end.
    html = b"<script>a<style>b<nav>c<template>d<svg>e<p>tail"
    assert extract(html, "utf-8")[1] == "cde\ntail"
