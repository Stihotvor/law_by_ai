"""QA cases 005, 006 and 031 of Polish full-text search: paths that need no database."""

import morfeusz2
import pytest

from core import polish_text
from plugins.relational_db.postgres import PostgreSQLStore


def _no_database(self: PostgreSQLStore) -> None:
    raise AssertionError("no database call expected")


@pytest.mark.parametrize("query", ["", "  §§ -- ?! _ "], ids=["qa_005", "qa_006"])
def test_qa_005_006_query_without_words(monkeypatch: pytest.MonkeyPatch, query: str) -> None:
    monkeypatch.setattr(PostgreSQLStore, "_ensure_initialized", _no_database)

    assert PostgreSQLStore().search_documents(query) == []


def test_qa_031_analyser_load_error_reaches_the_searcher(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def broken(**_: object) -> None:
        raise RuntimeError("no dictionary")

    monkeypatch.setattr(PostgreSQLStore, "_ensure_initialized", _no_database)
    monkeypatch.setattr(morfeusz2, "Morfeusz", broken)
    monkeypatch.setattr(polish_text, "_analyser", None)
    polish_text._cached_forms.cache_clear()

    with pytest.raises(RuntimeError, match="no dictionary"):
        PostgreSQLStore().search_documents("dzieci")
