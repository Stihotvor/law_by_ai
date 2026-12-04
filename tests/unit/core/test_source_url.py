"""Unit tests for ``core.source_url.normalize_source_url``."""

import random
import time

import pytest
from factories.source_url_corpus import CORPUS

from core.source_url import normalize_source_url

EQUAL_PAIRS: list[tuple[str, str]] = [
    ("https://x/a", "https://x/a/"),
    ("HTTPS://X.Example/a", "https://x.example/a"),
    ("https://x/a#s1", "https://x/a"),
    ("https://x/a?utm_source=m&id=3", "https://x/a?id=3"),
    ("https://x/a?b=1&a=2", "https://x/a?a=2&b=1"),
    ("https://x", "https://x/"),
    ("https://x/a%2fb", "https://x/a%2Fb"),
    ("", "   "),
    ("https://x/a?q=1", "  https://x/a?q=1#f "),
]


@pytest.mark.parametrize(("left", "right"), EQUAL_PAIRS)
def test_equal_urls_get_one_form(left: str, right: str) -> None:
    assert normalize_source_url(left) == normalize_source_url(right)


def test_different_documents_stay_distinct() -> None:
    assert normalize_source_url("https://x/a?id=3") != normalize_source_url("https://x/a?id=4")


def test_ref_is_kept_and_tracking_is_stripped() -> None:
    url = "https://x/a?ref=7&utm_source=m&fbclid=1&gclid=2&mc_cid=3&mc_eid=4"
    assert normalize_source_url(url) == "https://x/a?ref=7"


def test_host_percent_encoding_is_not_uppercased() -> None:
    assert normalize_source_url("https://x%2fy.com/a%2f") == "https://x%2fy.com/a%2F"


@pytest.mark.parametrize("url", ["http://[::1", "http://x:99999/a", "", "  no-scheme  "])
def test_invalid_input_returns_trimmed_input(url: str) -> None:
    assert normalize_source_url(url) == url.strip()


@pytest.mark.parametrize(("raw", "expected"), CORPUS)
def test_corpus_expected_values(raw: str, expected: str) -> None:
    assert normalize_source_url(raw) == expected


@pytest.mark.parametrize(("raw", "_expected"), CORPUS)
def test_idempotent(raw: str, _expected: str) -> None:
    once = normalize_source_url(raw)
    assert normalize_source_url(once) == once


@pytest.mark.parametrize(("raw", "_expected"), CORPUS)
def test_output_is_not_longer_than_trimmed_input(raw: str, _expected: str) -> None:
    assert len(normalize_source_url(raw)) <= len(raw.strip())


def _padded_long_url(total: int) -> str:
    """URL of exactly *total* characters with a fragment and a utm_source parameter."""
    tail = "?utm_source=m#frag"
    head = "https://x.example/"
    return head + "p" * (total - len(head) - len(tail)) + tail


def test_1024_char_url_never_grows_with_or_without_padding() -> None:
    url = _padded_long_url(1024)
    assert len(url) == 1024
    for raw in (url, f"     {url}     "):
        result = normalize_source_url(raw)
        assert len(result) <= len(raw.strip()) <= 1024
        assert result == url.split("?")[0]


def test_long_url_is_not_truncated() -> None:
    url = "https://x.example/" + "p" * (1100 - len("https://x.example/"))
    assert len(url) == 1100
    assert normalize_source_url(url) == url
    upper = "HTTPS://X.EXAMPLE/" + "p" * 1082 + "/"
    assert normalize_source_url(upper) == url


_FUZZ_ALPHABET = [
    "https://",
    "x",
    "/",
    " ",
    "?",
    "#",
    "a",
    "=",
    "&",
    "%2f",
    "utm_a=1",
    "\t",
    ":",
    "@",
]


def test_seeded_fuzz_is_idempotent_and_never_longer() -> None:
    rng = random.Random(1)  # noqa: S311 (deterministic test data, not security)
    for _ in range(5000):
        raw = "".join(rng.choice(_FUZZ_ALPHABET) for _ in range(rng.randint(1, 10)))
        once = normalize_source_url(raw)
        assert normalize_source_url(once) == once, repr(raw)
        assert len(once) <= len(raw.strip()), repr(raw)


@pytest.mark.parametrize("unit", [" /", " ?", " #", "/ /"])
@pytest.mark.parametrize("repeats", [9, 100, 1000])
def test_repeated_trailing_patterns_are_idempotent(unit: str, repeats: int) -> None:
    once = normalize_source_url("https://x/a" + unit * repeats)
    assert normalize_source_url(once) == once


@pytest.mark.parametrize("unit", [" /", " #", "/ /"])
@pytest.mark.parametrize("repeats", [9, 100, 1000])
def test_repeated_trailing_patterns_collapse(unit: str, repeats: int) -> None:
    assert normalize_source_url("https://x/a" + unit * repeats) == "https://x/a"


@pytest.mark.parametrize("unit", [" /", " ?&", "%2f %2F"])
def test_adversarial_long_input_is_fast_and_idempotent(unit: str) -> None:
    raw = "https://x/a" + unit * (20000 // len(unit))
    start = time.perf_counter()
    once = normalize_source_url(raw)
    assert time.perf_counter() - start < 0.5
    assert normalize_source_url(once) == once
    assert len(once) <= len(raw.strip())


def test_space_before_a_retained_query_keeps_documents_distinct() -> None:
    spaced = normalize_source_url("https://x/a ?id=3")
    assert spaced == "https://x/a ?id=3"
    assert spaced != normalize_source_url("https://x/a?id=3")
