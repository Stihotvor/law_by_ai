"""Shared text helper."""

import unicodedata


def fold(text: str) -> str:
    """Lower-case, drop combining marks and map the Polish l-stroke to l."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    kept = "".join(c for c in decomposed if not unicodedata.combining(c))
    return kept.replace("ł", "l")
