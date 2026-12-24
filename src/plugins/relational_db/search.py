"""Build ``legal_document.search_vector`` for the store and the migration (issue #85).

No ORM session is used here, so a migration can call these functions.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import Text, func, literal, literal_column
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.sql import ColumnElement

from core.polish_text import index_terms


def search_vector(title_terms: str, content_terms: str) -> ColumnElement[Any]:
    """Return the vector expression; only the two term strings are bound parameters."""
    title, content = (
        func.setweight(
            func.to_tsvector(literal_column("'simple'"), literal(terms, Text)),
            literal_column(weight),
        )
        for terms, weight in ((title_terms, "'A'"), (content_terms, "'D'"))
    )
    return title.op("||", return_type=TSVECTOR)(content)


def terms_of(title: object, content: object) -> tuple[str, str]:
    """Index terms of two values; a non-string is left to the database constraint."""
    return index_terms(
        title if isinstance(title, str) else "",
        content if isinstance(content, str) else "",
    )


def payload_terms(document: dict[str, Any]) -> tuple[str, str] | None:
    """Terms of a payload that has both title and content, else ``None``."""
    if "title" not in document or "content" not in document:
        return None
    return terms_of(document["title"], document["content"])
