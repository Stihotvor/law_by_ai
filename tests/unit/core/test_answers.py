"""The answer error type and the procedure validation rules on validate_answer."""

import re
from datetime import UTC, date, datetime
from uuid import uuid4

import pytest

from core.answers import (
    MAX_CITATIONS,
    MAX_DOCUMENT_ID_LENGTH,
    MAX_LABEL_LENGTH,
    MAX_NOTICE_LENGTH,
    MAX_PROCEDURE_SLUG_LENGTH,
    MAX_QUESTION_LENGTH,
    MAX_QUOTE_LENGTH,
    AnswerStoreError,
    ProcedureRef,
    StoredAnswer,
    validate_answer,
    validate_list_limit,
)
from core.citations import MAX_URL_LENGTH, Answer, Citation, NoReliableAnswer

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


# --- text caps, citation count, list limit: exact bounds and messages ----------------


def _rejects(message: str, question: str, result: Answer | NoReliableAnswer) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        validate_answer(question, result)


def _with(**over: object) -> Answer:
    """An answer whose only citation skips its own checks, so ours must catch *over*."""
    citation = _citation()
    for name, value in over.items():
        object.__setattr__(citation, name, value)
    return Answer(citations=(citation,), confidence=0.9, notice=NOTICE)


def _result(kind: type, **over: object) -> Answer | NoReliableAnswer:
    result = _answer() if kind is Answer else _refusal()
    for name, value in over.items():
        object.__setattr__(result, name, value)
    return result


def test_question_cap_and_blank() -> None:
    validate_answer("q" * MAX_QUESTION_LENGTH, _answer())
    _rejects("question is longer than 4000 characters", "q" * (MAX_QUESTION_LENGTH + 1), _answer())
    for blank in ("", " \n"):
        _rejects("question must not be blank", blank, _answer())


CITATION_CAPS = [
    ("source_url", MAX_URL_LENGTH),
    ("quote", MAX_QUOTE_LENGTH),
    ("law", MAX_LABEL_LENGTH),
    ("article", MAX_LABEL_LENGTH),
    ("paragraph", MAX_LABEL_LENGTH),
    ("document_id", MAX_DOCUMENT_ID_LENGTH),
]


@pytest.mark.parametrize(("field", "cap"), CITATION_CAPS)
def test_citation_text_cap(field: str, cap: int) -> None:
    validate_answer("question", _with(**{field: "x" * cap}))
    _rejects(
        f"{field} is longer than {cap} characters", "question", _with(**{field: "x" * (cap + 1)})
    )


@pytest.mark.parametrize("field", ["source_url", "quote"])
def test_required_citation_text_must_not_be_blank(field: str) -> None:
    _rejects(f"{field} must not be blank", "question", _with(**{field: " "}))


@pytest.mark.parametrize("field", ["law", "article", "paragraph", "document_id"])
@pytest.mark.parametrize("value", [None, "", " "])
def test_optional_citation_text_may_be_missing_or_blank(field: str, value: str | None) -> None:
    validate_answer("question", _with(**{field: value}))


@pytest.mark.parametrize(
    ("kind", "field"), [(Answer, "citations"), (NoReliableAnswer, "closest_sources")]
)
def test_citation_count_cap(kind: type, field: str) -> None:
    one = _citation()
    validate_answer("question", _result(kind, **{field: (one,) * MAX_CITATIONS}))
    too_many = _result(kind, **{field: (one,) * (MAX_CITATIONS + 1)})
    _rejects("more than 100 citations", "question", too_many)


def test_answer_needs_a_citation_and_a_refusal_does_not() -> None:
    _rejects("an Answer needs at least one citation", "question", _result(Answer, citations=()))
    validate_answer("question", _result(NoReliableAnswer, closest_sources=()))


@pytest.mark.parametrize("kind", [Answer, NoReliableAnswer])
def test_notice_cap_and_blank(kind: type) -> None:
    validate_answer("question", _result(kind, notice="n" * MAX_NOTICE_LENGTH))
    _rejects(
        "notice is longer than 2000 characters",
        "question",
        _result(kind, notice="n" * (MAX_NOTICE_LENGTH + 1)),
    )
    _rejects("notice must not be blank", "question", _result(kind, notice=" "))


def test_every_citation_is_checked() -> None:
    bad = _citation()
    object.__setattr__(bad, "quote", " ")
    _rejects("quote must not be blank", "question", _result(Answer, citations=(_citation(), bad)))


@pytest.mark.parametrize(
    ("result", "procedure", "message"),
    [
        (_refusal(), ProcedureRef("some-slug", 1), "a refusal must not carry a procedure"),
        (_answer(), ProcedureRef("Bad", 1), "procedure.slug is invalid or longer than 128"),
        (_answer(), ProcedureRef("some-slug", 0), "procedure.revision must be at least 1"),
    ],
)
def test_procedure_error_message_is_exact(
    result: Answer | NoReliableAnswer, procedure: ProcedureRef, message: str
) -> None:
    with pytest.raises(ValueError, match=f"^{re.escape(message)}$"):
        validate_answer("question", result, procedure=procedure)


@pytest.mark.parametrize("limit", [1, 100])
def test_list_limit_bounds_are_ok(limit: int) -> None:
    validate_list_limit(limit)


@pytest.mark.parametrize("limit", [0, 101])
def test_list_limit_out_of_range(limit: int) -> None:
    with pytest.raises(ValueError, match=r"^limit must be between 1 and 100$"):
        validate_list_limit(limit)


@pytest.mark.parametrize(
    ("note", "checked"), [("Call", None), (None, date(2026, 1, 2)), ("  ", date(2026, 1, 2))]
)
def test_a_half_or_blank_office_note_is_rejected(note: str | None, checked: date | None) -> None:
    citation = Citation(
        "https://example.org/a", "q", 0.9, verify_with_office=note, last_checked=checked
    )
    with pytest.raises(ValueError, match="verify_with_office"):
        validate_answer("q", Answer((citation,), 0.9, "notice"))
