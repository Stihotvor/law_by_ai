"""Input rules of the saved checklist progress."""

import pytest

from core import progress
from core.procedures import models
from core.progress import ProgressStoreError, validate_revision, validate_step_ref


def test_caps_and_pattern_match_the_procedure_models() -> None:
    assert progress.MAX_SLUG_LENGTH == models.MAX_SLUG_CHARS
    assert progress.MAX_STEP_KEY_LENGTH == models.MAX_STEP_KEY_CHARS
    assert progress._KEBAB_PATTERN.pattern == models.KEBAB_PATTERN


def test_valid_references_pass() -> None:
    validate_step_ref("a" * progress.MAX_SLUG_LENGTH, "b" * progress.MAX_STEP_KEY_LENGTH)
    validate_step_ref("residence-card", "step-1")
    validate_revision(1)


@pytest.mark.parametrize("bad", ["", "Not-Kebab", "a b", "a\n", "a_b", "-a"])
def test_bad_text_is_refused_without_an_echo(bad: str) -> None:
    with pytest.raises(ValueError, match=r"^slug is invalid"):
        validate_step_ref(bad, "key")
    with pytest.raises(ValueError, match=r"^step_key is invalid"):
        validate_step_ref("slug", bad)


def test_too_long_text_is_refused() -> None:
    with pytest.raises(ValueError, match="slug"):
        validate_step_ref("a" * (progress.MAX_SLUG_LENGTH + 1), "key")
    with pytest.raises(ValueError, match="step_key"):
        validate_step_ref("slug", "b" * (progress.MAX_STEP_KEY_LENGTH + 1))


@pytest.mark.parametrize("revision", [0, -1])
def test_revision_below_one_is_refused(revision: int) -> None:
    with pytest.raises(ValueError, match="revision"):
        validate_revision(revision)


def test_store_error_holds_the_operation_and_the_sqlstate() -> None:
    error = ProgressStoreError("confirm", "23503")
    assert (error.operation, error.sqlstate) == ("confirm", "23503")
    assert str(error) == "progress store failed: operation=confirm sqlstate=23503"
