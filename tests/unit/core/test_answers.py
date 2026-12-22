"""The answer error type and the procedure validation rules on validate_answer."""

from datetime import UTC, datetime
from uuid import uuid4

import pytest

from core.answers import (
    MAX_PROCEDURE_SLUG_LENGTH,
    AnswerStoreError,
    ProcedureRef,
    StoredAnswer,
    validate_answer,
)
from core.citations import Answer, Citation, NoReliableAnswer

NOTICE = "This is not legal advice."


def test_error_holds_only_operation_and_sqlstate() -> None:
    err = AnswerStoreError("save", "23503")
    assert (err.operation, err.sqlstate) == ("save", "23503")
    assert str(err) == "answer store failed: operation=save sqlstate=23503"
    assert AnswerStoreError("get").sqlstate is None


def _citation() -> Citation:
    return Citation(
        source_url="https://example.gov.pl/0",
        quote="a quote",
        confidence=0.9,
    )


def _answer() -> Answer:
    return Answer(citations=(_citation(),), confidence=0.9, notice=NOTICE)


def _refusal() -> NoReliableAnswer:
    return NoReliableAnswer(closest_sources=(_citation(),), notice=NOTICE)


def test_validate_answer_allows_no_procedure_with_answer() -> None:
    validate_answer("question", _answer(), procedure=None)


def test_validate_answer_allows_no_procedure_with_refusal() -> None:
    validate_answer("question", _refusal(), procedure=None)


def test_validate_answer_rejects_procedure_with_refusal() -> None:
    with pytest.raises(ValueError, match="refusal"):
        validate_answer("question", _refusal(), procedure=ProcedureRef("some-slug", 1))


def test_validate_answer_rejects_slug_over_max_length() -> None:
    slug = "a" * (MAX_PROCEDURE_SLUG_LENGTH + 1)
    with pytest.raises(ValueError, match="slug"):
        validate_answer("question", _answer(), procedure=ProcedureRef(slug, 1))


def test_validate_answer_allows_slug_at_max_length() -> None:
    slug = "a" * MAX_PROCEDURE_SLUG_LENGTH
    validate_answer("question", _answer(), procedure=ProcedureRef(slug, 1))


@pytest.mark.parametrize("slug", ["Some-Slug", "-leading-hyphen", "has_underscore"])
def test_validate_answer_rejects_bad_kebab_slug(slug: str) -> None:
    with pytest.raises(ValueError, match="slug"):
        validate_answer("question", _answer(), procedure=ProcedureRef(slug, 1))


def test_validate_answer_rejects_revision_below_one() -> None:
    with pytest.raises(ValueError, match="revision"):
        validate_answer("question", _answer(), procedure=ProcedureRef("some-slug", 0))


def test_validate_answer_allows_revision_one() -> None:
    validate_answer("question", _answer(), procedure=ProcedureRef("some-slug", 1))


def test_stored_answer_procedure_defaults_to_none() -> None:
    stored = StoredAnswer(
        id=uuid4(),
        user_id="user-1",
        question="question",
        result=_answer(),
        created_at=datetime.now(UTC),
    )
    assert stored.procedure is None


def test_procedure_ref_fields() -> None:
    ref = ProcedureRef("some-slug", 3)
    assert ref.slug == "some-slug"
    assert ref.revision == 3
