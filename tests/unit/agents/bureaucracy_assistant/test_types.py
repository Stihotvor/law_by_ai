"""Tests for the bureaucracy assistant types, errors and port."""

import math
from datetime import date

import pytest

from agents.bureaucracy_assistant.errors import (
    BureaucracyAssistantError,
    QuestionTooLongError,
)
from agents.bureaucracy_assistant.types import Candidate, Checklist, Step
from core.citations import Answer, Citation


def _step() -> Step:
    return Step(
        key="s1",
        text="Go to the office",
        source_url="https://example.gov.pl/a",
        last_checked=date(2026, 1, 1),
        verify_with_office="Ask the office",
    )


def test_step_default_state() -> None:
    assert _step().state == "needs_confirmation"


@pytest.mark.parametrize("score", [math.nan, True])
def test_candidate_rejects_non_number_score(score: float) -> None:
    with pytest.raises(ValueError, match=r"^score must be a number in \[0, 1\]$"):
        Candidate(slug="a", title="A", score=score)


@pytest.mark.parametrize("score", [1.01, -0.01])
def test_candidate_rejects_out_of_range_score(score: float) -> None:
    with pytest.raises(ValueError, match=r"^score must be in \[0, 1\]$"):
        Candidate(slug="a", title="A", score=score)


@pytest.mark.parametrize("score", [0.0, 1.0])
def test_candidate_accepts_bounds(score: float) -> None:
    assert Candidate(slug="a", title="A", score=score).score == score


def test_checklist_carries_language_and_runner_up() -> None:
    checklist = Checklist(
        slug="pesel",
        title="PESEL",
        steps=(_step(),),
        language="pl",
        notice="n",
        answer=Answer(
            citations=(
                Citation(
                    source_url="https://example.gov.pl/a",
                    quote="Go to the office",
                    confidence=0.9,
                    document_id="s1",
                ),
            ),
            confidence=0.9,
            notice="n",
        ),
        revision=3,
        runner_up="residence-card",
    )
    assert checklist.language == "pl"
    assert checklist.runner_up == "residence-card"


def test_typed_errors() -> None:
    assert issubclass(QuestionTooLongError, BureaucracyAssistantError)
    assert issubclass(QuestionTooLongError, Exception)
