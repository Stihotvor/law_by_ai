"""Keys of laws and articles in the legal graph.

A law key is its ELI id (``DU/1964/93``). An article key adds the article number
(``DU/1964/93#art-5a``). A superscript is written with ``^`` (``art-22^1``).
"""

from __future__ import annotations

import re
from typing import Final

# Same rule as the ELI id of the Sejm source (agents.fetch.sources.sejm_eli).
_LAW: Final = re.compile(r"[A-Z]{2,10}/[0-9]{4}/[0-9]{1,6}")
_ARTICLE: Final = re.compile(r"[0-9]{1,5}[a-z]{0,4}(\^[0-9]{1,3})?")
_ARTICLE_MARK: Final = "#art-"


def is_law_key(value: object) -> bool:
    """Whether *value* is an ELI id of a law."""
    return isinstance(value, str) and _LAW.fullmatch(value) is not None


def check_law_key(value: object) -> str:
    """Return *value* when it is a law key, else raise ``ValueError``."""
    if not isinstance(value, str) or not is_law_key(value):
        raise ValueError("law key must be an ELI id such as DU/1964/93")
    return value


def article_key(law_key: str, article: str) -> str:
    """Return the key of *article* (``5a``, ``22^1``) of the law *law_key*."""
    check_law_key(law_key)
    if not _ARTICLE.fullmatch(article):
        raise ValueError("article must be a number such as 5, 5a or 22^1")
    return f"{law_key}{_ARTICLE_MARK}{article}"


def law_of(key: str) -> str:
    """Return the law key of a law key or an article key."""
    law, mark, article = key.partition(_ARTICLE_MARK)
    if mark and not _ARTICLE.fullmatch(article):
        raise ValueError("article must be a number such as 5, 5a or 22^1")
    return check_law_key(law)
