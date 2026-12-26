"""The status of a changed text and the bound of ``get_recent_changes``, without a database."""

from __future__ import annotations

import pytest

from core.documents import MAX_RECENT_CHANGES
from data.models import LegalDocument
from plugins.relational_db.postgres import PostgreSQLStore, _review_again


@pytest.mark.parametrize(("new", "status"), [("a b", "approved"), ("a  c", "needs_review")])
def test_only_a_changed_text_loses_the_approval(new: str, status: str) -> None:
    row = LegalDocument(content=new, status="approved")
    _review_again(row, "a  b")
    assert row.status == status


@pytest.mark.parametrize("limit", [0, MAX_RECENT_CHANGES + 1])
def test_a_limit_out_of_bounds_is_refused_before_the_database(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        PostgreSQLStore().get_recent_changes(limit=limit)
