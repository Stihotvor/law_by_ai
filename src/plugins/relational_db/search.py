"""Search expressions of ``legal_document.search_vector`` (issue #85).

No ORM session is used here, so a migration can call these functions. Revision
``f3b8c1d52a47`` imports :func:`search_vector` and :func:`terms_of`, so both
signatures must stay compatible with it.
"""

from __future__ import annotations

from functools import reduce
from typing import Any

from sqlalchemy import SQLColumnExpression, Text, bindparam, func, literal, literal_column, select
from sqlalchemy.dialects.postgresql import TSQUERY, TSVECTOR
from sqlalchemy.sql import ColumnElement

from core.polish_text import index_terms

# PostgreSQL gives these operators equal precedence. These values make SQLAlchemy
# put parentheses around an OR group inside AND.
_OR_PRECEDENCE = 5
_AND_PRECEDENCE = 6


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


def _form_query(form: str) -> ColumnElement[Any]:
    # The name keeps the anonymous ``param_N`` numbering for the other values.
    value = bindparam("form", form, type_=Text, unique=True)
    return func.plainto_tsquery(literal_column("'simple'"), value, type_=TSQUERY)


def any_word_query(groups: list[tuple[str, ...]]) -> ColumnElement[Any]:
    """Return the ``tsquery`` that matches any form of any word."""
    return reduce(
        lambda left, right: left.op("||", _OR_PRECEDENCE, return_type=TSQUERY)(right),
        (_form_query(form) for forms in groups for form in forms),
    )


def ts_query(groups: list[tuple[str, ...]]) -> ColumnElement[Any]:
    """Return the ``tsquery``: forms of one word joined with OR, words with AND."""
    any_of = (
        reduce(
            lambda left, right: left.op("||", _OR_PRECEDENCE, return_type=TSQUERY)(right),
            map(_form_query, forms),
        )
        for forms in groups
    )
    return reduce(
        lambda left, right: left.op("&&", _AND_PRECEDENCE, return_type=TSQUERY)(right), any_of
    )


def matches(id_column: SQLColumnExpression[Any], query: ColumnElement[Any]) -> ColumnElement[bool]:
    """Rows whose vector matches *query*, found by the GIN index.

    ``search_document_ids`` applies the read rule of the current tenant setting. A plain
    ``search_vector @@ query`` cannot use the index under row level security.
    """
    return id_column.in_(select(func.public.search_document_ids(query)))
