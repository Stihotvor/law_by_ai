"""Drift test: the frozen normalizer in the migration equals the live function.

A rule change in ``core.source_url`` must update the corpus and add a new
migration on purpose; this test fails until it does.
"""

import importlib.util
from pathlib import Path
from types import ModuleType

import pytest
from factories.source_url_corpus import CORPUS

from core.source_url import normalize_source_url

VERSIONS = Path(__file__).resolve().parents[2] / "migrations" / "versions"
REVISION_FILE = next(VERSIONS.glob("*_rejected_document_source_url_norm.py"))


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("rev_source_url_norm", REVISION_FILE)
    assert spec is not None
    assert spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


FROZEN = _load()


def test_revision_follows_the_answer_tables_head() -> None:
    assert FROZEN.down_revision == "e5a3c91d7b24"


@pytest.mark.parametrize(("raw", "expected"), CORPUS)
def test_frozen_copy_matches_live_function(raw: str, expected: str) -> None:
    assert FROZEN.frozen_normalize_source_url(raw) == normalize_source_url(raw) == expected
