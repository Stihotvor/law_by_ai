"""Document processor, part 1: chunk offsets and metadata."""

from __future__ import annotations

import time
from datetime import UTC, date, datetime
from itertools import pairwise
from typing import Any

import pytest

from agents.document_processor import (
    MAX_CHUNK_CHARS,
    MIN_CHUNK_CHARS,
    OVERLAP_CHARS,
    DocumentProcessorAgent,
)
from core.answers import MAX_QUOTE_LENGTH

URL = "https://example.pl/a"
SENTENCE = "Rodzic składa wniosek w urzędzie gminy. "


def _document(content: str, **extra: Any) -> dict[str, Any]:
    return {"id": "doc-1", "content": content, "source_url": URL, "metadata": None, **extra}


def _chunk(content: str, **extra: Any) -> list[Any]:
    return DocumentProcessorAgent().chunk(_document(content, **extra))


def test_chunks_keep_offsets_and_source() -> None:
    content = (SENTENCE * 200)[:5000]

    chunks = _chunk(content)

    assert len(chunks) > 1
    assert [c.position for c in chunks] == list(range(len(chunks)))
    for chunk in chunks:
        assert chunk.text == content[chunk.start : chunk.end]
        assert chunk.source_url == URL
        assert chunk.document_id == "doc-1"
        assert 0 < len(chunk.text) <= MAX_CHUNK_CHARS
        assert chunk.text == chunk.text.strip()


@pytest.mark.parametrize(
    "content",
    [
        SENTENCE * 100,
        "a" * 5000,
        "słowo " * 1000,
        "\n\n".join(["Art. 1. " + "x y " * 80] * 20),
        "a" * 700 + " " * 3000 + "b" * 700,
    ],
)
def test_no_visible_character_is_lost(content: str) -> None:
    covered: set[int] = set()
    for chunk in _chunk(content):
        covered.update(range(chunk.start, chunk.end))

    missing = [i for i, char in enumerate(content) if not char.isspace() and i not in covered]

    assert missing == []


def test_neighbours_overlap_and_begin_at_a_word() -> None:
    content = SENTENCE * 100
    chunks = _chunk(content)

    for left, right in pairwise(chunks):
        assert left.start < right.start < left.end
        assert left.end - right.start <= OVERLAP_CHARS
        assert content[right.start - 1].isspace()


@pytest.mark.parametrize("mark", ["\n\n", "\n", ". ", " "])
def test_cut_prefers_the_break_in_the_window(mark: str) -> None:
    head = "x" * (MIN_CHUNK_CHARS + 50)
    content = head + mark + "y" * 2000

    first = _chunk(content)[0]

    assert first.text == (head + mark).strip()


def test_blank_line_wins_over_a_later_space() -> None:
    head = "x" * (MIN_CHUNK_CHARS + 10)
    content = head + "\n\n" + "y" * 100 + " " + "z" * 2000

    assert _chunk(content)[0].text == head


def test_text_with_no_break_is_cut_at_the_limit() -> None:
    chunks = _chunk("a" * 3000)

    assert (chunks[0].start, chunks[0].end) == (0, MAX_CHUNK_CHARS)
    assert chunks[1].start == MAX_CHUNK_CHARS - OVERLAP_CHARS
    assert chunks[-1].end == 3000


@pytest.mark.parametrize("content", ["", "   ", "\n\t \n"])
def test_text_with_nothing_visible_gives_no_chunks(content: str) -> None:
    assert _chunk(content) == []


def test_short_text_is_one_chunk() -> None:
    (chunk,) = _chunk("  Krótki tekst.\n")

    assert (chunk.start, chunk.end, chunk.text) == (2, 15, "Krótki tekst.")
    assert chunk.chunk_id == "doc-1:0"


def test_metadata_comes_from_the_document() -> None:
    chunks = _chunk(
        SENTENCE * 60,
        area="family",
        jurisdiction="PL",
        doc_type="act",
        published_at=date(2024, 1, 2),
        metadata={"area": "tax"},
    )

    assert len(chunks) > 1
    assert {(c.area, c.jurisdiction, c.doc_type, c.doc_date) for c in chunks} == {
        ("family", "PL", "act", date(2024, 1, 2))
    }


def test_metadata_falls_back_to_the_metadata_field() -> None:
    (chunk,) = _chunk(
        "Tekst", area=None, metadata={"area": "tax", "published_at": "2024-01-02T00:00:00+01:00"}
    )

    assert (chunk.area, chunk.jurisdiction, chunk.doc_type) == ("tax", None, None)
    assert chunk.doc_date == date(2024, 1, 2)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (datetime(2024, 5, 6, 7, tzinfo=UTC), date(2024, 5, 6)),
        ("2024-05-06", date(2024, 5, 6)),
        ("not a date", None),
        (20240506, None),
        (None, None),
    ],
)
def test_document_date_values(value: object, expected: date | None) -> None:
    (chunk,) = _chunk("Tekst", published_at=value)

    assert chunk.doc_date == expected


@pytest.mark.parametrize("value", ["", 5, ["family"]])
def test_facet_that_is_not_text_is_none(value: object) -> None:
    (chunk,) = _chunk("Tekst", area=value)

    assert chunk.area is None


def test_a_chunk_fits_in_a_stored_quote() -> None:
    assert MAX_CHUNK_CHARS <= MAX_QUOTE_LENGTH


def test_large_text_is_split_in_linear_time() -> None:
    started = time.monotonic()

    chunks = _chunk("słowo " * 830_000)

    assert len(chunks) > 4000
    assert time.monotonic() - started < 20
