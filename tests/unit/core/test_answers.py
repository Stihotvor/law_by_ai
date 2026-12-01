"""The answer error type (the rules are tested through the store)."""

from core.answers import AnswerStoreError


def test_error_holds_only_operation_and_sqlstate() -> None:
    err = AnswerStoreError("save", "23503")
    assert (err.operation, err.sqlstate) == ("save", "23503")
    assert str(err) == "answer store failed: operation=save sqlstate=23503"
    assert AnswerStoreError("get").sqlstate is None
