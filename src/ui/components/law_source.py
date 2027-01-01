"""What the law pages say about where a wording comes from, and how they link to it."""

from __future__ import annotations

from datetime import date

from core.law_versions.build import ArticleVersion
from core.law_versions.search import InForce, LawHit

__all__ = ["ACTS", "FIRST_DAY", "LINK_PARAMS", "READ_TAB", "official", "set_by"]

ACTS = "https://api.sejm.gov.pl/eli/acts/"
# The first day that the date box and a link of Law on a date accept.
FIRST_DAY = date(1945, 1, 1)
# The query parameters of a link to one article on one day. The question is never in them.
LINK_PARAMS = ("law", "article", "date")
# The tab of Law on a date that reads one law; another page can open it.
READ_TAB = "Read a law"


def official(hit: LawHit | InForce) -> tuple[str, str]:
    """The act whose official text to open for this wording, and what that act is.

    No act for a wording built before the sources were recorded.
    """
    version = hit.version
    if not version.law_title:
        return "", "The official text of this wording is not recorded yet."
    if version.printed_in:
        return version.printed_in, f"Consolidated text {version.printed_in}"
    changed_by = version.source.split(";")[-1].split()
    if changed_by:
        act = changed_by[0]
        return act, f"Amending act {act}. No consolidated text loaded has this wording."
    return hit.law_key, f"Original act {hit.law_key}. No loaded text prints exactly this wording."


def set_by(version: ArticleVersion) -> str:
    """Who set the wording, or nothing when it is not recorded."""
    if not version.source:
        return ""
    acts = "; ".join(dict.fromkeys(version.source.split("; ")))
    return f"Wording set by {acts}"
