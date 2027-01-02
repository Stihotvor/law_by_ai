"""Short Polish names of the laws, shown where the full title is too long.

A law without an entry keeps its full title. The full title and the number are shown in
the details of a wording.
"""

from __future__ import annotations

__all__ = ["short_name"]

_SHORT_NAMES = {
    "DU/1964/93": "Kodeks cywilny",
    "DU/1964/59": "Kodeks rodzinny i opiekuńczy",
    "DU/1974/141": "Kodeks pracy",
    "DU/1991/350": "ustawa o PIT",
    "DU/2013/1650": "ustawa o cudzoziemcach",
    "DU/2010/1700": "ustawa o równym traktowaniu",
}


def short_name(law_key: str, title: str = "") -> str:
    """The short name of the law, else its title, else its id."""
    return _SHORT_NAMES.get(law_key) or title or law_key
