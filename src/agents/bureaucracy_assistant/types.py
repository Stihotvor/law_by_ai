"""Result types of the bureaucracy assistant."""

import math
from dataclasses import dataclass
from datetime import date
from typing import Literal

from core.citations import Answer


@dataclass(frozen=True)
class Step:
    """One checklist step. Always starts as needs_confirmation."""

    key: str
    text: str
    source_url: str
    last_checked: date
    verify_with_office: str
    state: Literal["needs_confirmation"] = "needs_confirmation"


@dataclass(frozen=True)
class Candidate:
    """A procedure found by a retriever, with an absolute score in [0, 1].

    `revision` is the procedure revision the score was computed on. The agent refuses when it
    differs from the revision it loads, so a retriever over a mutable, versioned store must
    set it. None is valid only for a store without revisions (it then equals None on load).
    """

    slug: str
    title: str
    score: float
    revision: int | None = None

    def __post_init__(self) -> None:
        if isinstance(self.score, bool) or math.isnan(self.score):
            raise ValueError("score must be a number in [0, 1]")
        if not 0.0 <= self.score <= 1.0:
            raise ValueError("score must be in [0, 1]")


@dataclass(frozen=True)
class Checklist:
    """An ordered checklist for one procedure. `language` is "pl" or "en"."""

    slug: str
    title: str
    steps: tuple[Step, ...]
    language: str
    notice: str
    answer: Answer
    revision: int | None
    runner_up: str | None = None
    # Set when part of the text is not in `language`.
    note: str | None = None
