"""Turn a replay into the rows that the version store keeps."""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import date
from enum import StrEnum

from core.law_keys import check_law_key
from core.law_versions.replay import Replay

__all__ = [
    "PRINTED_EARLY",
    "ArticleVersion",
    "StartBasis",
    "Status",
    "build_versions",
    "join_reasons",
    "next_start",
]

# Why a wording needs review, besides the reason of a change that failed.
_DIFFERS = "differs from the next consolidated text"
PRINTED_EARLY = "the consolidated text already prints a later replacement"


class StartBasis(StrEnum):
    """Where ``valid_from`` comes from. The values match ck_law_version_start_basis."""

    UNKNOWN = "unknown"  # the date of the first consolidated text; the wording is older
    PARSED = "parsed"  # read from the amending act
    CHECKED = "checked"  # parsed, and the official metadata gives the same date


class Status(StrEnum):
    """How far a wording can be trusted. The values match ck_law_version_status."""

    VERIFIED = "verified"  # the article agrees with the next consolidated text
    UNVERIFIED = "unverified"  # there is no later consolidated text to compare with
    REVIEW = "review"  # a change failed, has no date, or the comparison differs


@dataclass(frozen=True)
class ArticleVersion:
    article: str  # as in core.law_keys: "22^1"
    position: int
    valid_from: date
    valid_to: date | None
    text: str | None  # None: the article did not exist
    status: Status
    source: str = ""
    start_basis: StartBasis = StartBasis.PARSED
    law_title: str = ""
    # The headings above the article in the law.
    location: str = ""
    # The consolidated text (ELI id) that prints this wording; empty when none does.
    printed_in: str = ""
    # Why the wording needs review; empty for another status and for older builds.
    doubt: str = ""


def join_reasons(*reasons: str) -> str:
    """Each reason once, in the order given, so that equal builds compare equal."""
    parts = (part for reason in reasons for part in reason.split("; ") if part)
    return "; ".join(dict.fromkeys(parts))


def next_start(version: ArticleVersion, following: ArticleVersion | None) -> StartBasis | None:
    """How the start of the wording that begins where *version* ends is known.

    ``None``: no wording begins there. A row with no text and an unknown start does not
    count, because it only says that the text of that day lacks the article.
    """
    if following is None or version.valid_to != following.valid_from:
        return None
    if following.text is None and following.start_basis is StartBasis.UNKNOWN:
        return None
    return following.start_basis


def build_versions(
    law_key: str,
    result: Replay,
    since: date,
    differing: Collection[str] | None,
    unprinted: Collection[str] = (),
    printed: Collection[str] = (),
) -> list[ArticleVersion]:
    """Versions of every article of *result*, which starts from the text of *since*.

    ``differing`` lists the articles that do not agree with the next consolidated text,
    ``None`` when there is no such text. Only a wording of the first text and the last
    compared wording are ``verified``; nothing else is checked. ``unprinted`` lists the
    articles whose last wording the next text does not print, only a later change of it.
    ``printed`` lists those whose later replacement the next text already prints.
    ``differing`` and ``printed`` must have a fixed order.
    """
    check_law_key(law_key)
    reasons: dict[str, list[str]] = {}
    for op, why in result.failed:
        reasons.setdefault(op.article, []).append(f"{op.source}: {why}" if op.source else why)
    for number in differing or ():
        reasons.setdefault(number, []).append(_DIFFERS)
    for number in printed:
        reasons.setdefault(number, []).append(PRINTED_EARLY)
    rows: list[ArticleVersion] = []
    for number in sorted(result.versions.keys() | (reasons.keys() - {""})):
        status = Status.REVIEW if number in reasons else Status.VERIFIED
        doubt = join_reasons(*reasons.get(number, ()))
        history = result.versions.get(number, [])
        kept = [v for v in history if v.valid_to is None or v.valid_to > since]
        article = number.replace("_", "^")
        for position, v in enumerate(kept):
            first = v.valid_from is None
            # A wording of the first text is a consolidated text, unless a part that it
            # prints ahead of its date was taken out.
            if status is Status.REVIEW:
                trust = status
            elif (first and number not in result.trimmed) or (
                v.valid_to is None and differing is not None and number not in unprinted
            ):
                trust = Status.VERIFIED
            else:
                trust = Status.UNVERIFIED
            rows.append(
                ArticleVersion(
                    article,
                    position,
                    v.valid_from or since,
                    v.valid_to,
                    v.text,
                    trust,
                    v.source,
                    StartBasis.UNKNOWN if first else StartBasis.PARSED,
                    doubt=doubt,
                )
            )
        if not kept:  # only the second text has it: nothing is known but the doubt
            rows.append(
                ArticleVersion(
                    article,
                    0,
                    since,
                    None,
                    None,
                    Status.REVIEW,
                    start_basis=StartBasis.UNKNOWN,
                    doubt=doubt,
                )
            )
    return rows
