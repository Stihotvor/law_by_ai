"""``core.content_hash``: which texts count as the same, and the frozen migration copy."""

from __future__ import annotations

import hashlib
import importlib.util
from pathlib import Path

import pytest

from core.content_hash import content_hash, text_digest
from data.models import LegalDocument

REVISION = "e10a5c7d9f31"
VERSIONS = Path(__file__).resolve().parents[3] / "migrations" / "versions"
CORPUS = ["", " \n", "Art. 1. Treść ustawy.", "za\u0301b", "a\u00a0b\tc\r\nd", "\ud800"]


@pytest.mark.parametrize(
    "same", ["Art. 1.\r\nTreść ", "\n Art.  1. \n\n Treść", "Art.\u00a01. Tres\u0301c\u0301"]
)
def test_layout_and_unicode_form_do_not_count(same: str) -> None:
    assert content_hash(same) == content_hash("Art. 1. Treść")


@pytest.mark.parametrize("other", ["Art. 2. Treść", "art. 1. Treść", "Art. 1.Treść", "Art. 1.", ""])
def test_a_changed_word_counts(other: str) -> None:
    assert content_hash(other) != content_hash("Art. 1. Treść")


def test_the_hash_is_sha256_of_the_words() -> None:
    assert content_hash("a  b") == hashlib.sha256(b"a b ").hexdigest()


def test_the_migration_copy_gives_the_same_hash() -> None:
    path = next(VERSIONS.glob(f"{REVISION}_*.py"))
    spec = importlib.util.spec_from_file_location("rev_content_hash", path)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)

    assert [module.frozen_content_hash(t) for t in CORPUS] == [content_hash(t) for t in CORPUS]


def test_setting_the_text_sets_the_hash() -> None:
    row = LegalDocument(id="d", content="a")
    assert row.content_hash == content_hash("a")

    row.content = "b"
    assert row.content_hash == content_hash("b")


def test_text_digest_is_sha256_of_the_exact_text() -> None:
    assert text_digest("Treść \n") == hashlib.sha256("Treść \n".encode()).hexdigest()
    assert (
        len({text_digest(t) for t in ["a b", "a  b", "a b\n", "z\u0301", "\u017a", "\ud800"]}) == 6
    )
