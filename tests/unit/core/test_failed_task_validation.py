"""Input rules of the failed-task registry (no database)."""

import pytest

from core.failed_tasks import (
    MAX_ARGS_BYTES,
    FailedTaskStoreError,
    args_size,
    validate_args,
    validate_list_limit,
    validate_record,
)

GOOD = {"source": "sejm", "external_id": "DU/2020/1"}


def _record(**kw: object) -> None:
    base: dict[str, object] = {
        "task_id": "abc",
        "task_name": "fetch_document",
        "args": GOOD,
        "error_class": "FetchTransportError",
        "reason_code": "permanent",
    }
    base.update(kw)
    validate_record(**base)  # type: ignore[arg-type]


def test_valid_record_passes() -> None:
    _record()
    _record(args={}, error_class="a.b.C_1", reason_code="retries_exhausted")


@pytest.mark.parametrize(
    "kw",
    [
        {"task_id": ""},
        {"task_id": "x" * 65},
        {"task_name": "other"},
        {"reason_code": "stuck"},
        {"error_class": ""},
        {"error_class": "1Bad"},
        {"error_class": "a b"},
        {"error_class": "A\n"},
        {"error_class": "A" * 129},
    ],
)
def test_bad_record_fields_raise(kw: dict[str, object]) -> None:
    with pytest.raises(ValueError):  # noqa: PT011
        _record(**kw)


def test_error_class_length_boundary() -> None:
    _record(error_class="A" * 128)


def test_args_key_outside_allowlist_raises() -> None:
    with pytest.raises(ValueError, match="allowlist"):
        validate_args({"content": "x"})


def test_args_non_string_value_raises() -> None:
    with pytest.raises(ValueError, match="strings"):
        validate_args({"source": 1})


def _padded(total: int) -> dict[str, str]:
    base = {"source": ""}
    pad = total - args_size(base)
    return {"source": "a" * pad}


def test_args_size_boundary() -> None:
    assert args_size(_padded(MAX_ARGS_BYTES)) == MAX_ARGS_BYTES
    validate_args(_padded(MAX_ARGS_BYTES))
    with pytest.raises(ValueError, match="4096"):
        validate_args(_padded(MAX_ARGS_BYTES + 1))


def test_args_size_counts_bytes_not_characters() -> None:
    assert args_size({"source": "ł"}) == args_size({"source": "l"}) + 1


@pytest.mark.parametrize("limit", [0, 101, -1])
def test_list_limit_out_of_range(limit: int) -> None:
    with pytest.raises(ValueError, match="limit"):
        validate_list_limit(limit)


@pytest.mark.parametrize("limit", [1, 100])
def test_list_limit_in_range(limit: int) -> None:
    validate_list_limit(limit)


def test_store_error_holds_operation_and_sqlstate_only() -> None:
    err = FailedTaskStoreError("record", "23505")
    assert str(err) == "failed task store failed: operation=record sqlstate=23505"
