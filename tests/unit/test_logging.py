"""JSON logs: fields, ids and removal of personal data, through the real processors."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from collections.abc import Callable, Iterator

import pytest
import structlog
from celery import signals
from structlog.testing import capture_logs

from core.observability import logging_setup
from core.observability.logging_setup import (
    PROCESSORS,
    bind_request_id,
    configure_logging,
    hash_tenant_id,
)
from tasks import celery_app

Lines = Callable[[], list[dict[str, object]]]


@pytest.fixture(autouse=True)
def clean_logging() -> Iterator[None]:
    """Remove the handler, the level and the bound context after each test."""
    root = logging.getLogger()
    level = root.level
    structlog.contextvars.clear_contextvars()
    root.removeHandler(logging_setup._handler)
    yield
    root.removeHandler(logging_setup._handler)
    root.setLevel(level)
    structlog.contextvars.clear_contextvars()
    structlog.reset_defaults()


@pytest.fixture
def lines(capsys: pytest.CaptureFixture[str]) -> Lines:
    configure_logging()
    return lambda: [json.loads(line) for line in capsys.readouterr().err.splitlines()]


def _capture(**event: object) -> dict[str, object]:
    configure_logging()
    with capture_logs(processors=PROCESSORS) as logs:
        structlog.get_logger("t").info("fetched", **event)
    return dict(logs[0])


def test_json_line_has_the_four_keys(lines: Lines) -> None:
    structlog.contextvars.bind_contextvars(request_id="r1")
    structlog.get_logger("t").info("fetched")
    (line,) = lines()
    assert line["event"] == "fetched"
    assert line["level"] == "info"
    assert line["request_id"] == "r1"
    assert str(line["timestamp"]).endswith("Z")


def test_stdlib_record_takes_the_same_path(lines: Lines) -> None:
    request_id = bind_request_id()
    logging.getLogger("a.b").warning("saved %d", 3, extra={"action": "x", "n": 1})
    (line,) = lines()
    line.pop("timestamp")
    assert line == {
        "event": "saved 3",
        "level": "warning",
        "logger": "a.b",
        "request_id": request_id,
        "action": "x",
        "n": 1,
    }


def test_new_request_drops_the_old_context() -> None:
    structlog.contextvars.bind_contextvars(task_id="old")
    first, second = bind_request_id(), bind_request_id()
    assert first != second
    assert structlog.contextvars.get_contextvars() == {"request_id": second}


def test_second_call_adds_no_second_handler(lines: Lines) -> None:
    configure_logging()
    logging.getLogger("a").info("once")
    assert len(lines()) == 1


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("login anna@example.com failed", "login ***@example.com failed"),
        ("email=Anna.Nowak+x@example.com", "email=***@example.com"),
        ("<a@x.pl>, b@y.pl", "<***@x.pl>, ***@y.pl"),
        ("email=\\u0142ucja@example.com", "email=***@example.com"),
        ("email=not-an-address", "email=[redacted]"),
        ("postgresql://app:s3cret@db:5432/law", "postgresql://app:***@db:5432/law"),
        ("no address @ all", "no address @ all"),
    ],
)
def test_email_is_masked_in_text(text: str, expected: str) -> None:
    assert _capture(note=text)["note"] == expected


def test_email_is_masked_in_the_message_and_in_nested_values(lines: Lines) -> None:
    logging.getLogger("a").info("from %s", "anna@example.com", extra={"d": {"x": ["anna@x.pl"]}})
    (line,) = lines()
    assert line["event"] == "from ***@example.com"
    assert line["d"] == {"x": ["***@x.pl"]}


def test_email_field_without_an_address_is_redacted() -> None:
    event = _capture(email="my-password")
    assert event["email"] == "[redacted]"


def test_masking_stays_linear_on_a_long_word() -> None:
    start = time.perf_counter()
    _capture(note="a" * 1_000_000 + " @")
    assert time.perf_counter() - start < 2


def test_tenant_id_is_hashed_everywhere() -> None:
    digest = hashlib.sha256(b"t-42").hexdigest()[:12]
    event = _capture(tenant_id="t-42", d=[{"tenant_id": "t-42"}], note="tenant_id='t-42' ok")
    assert hash_tenant_id("t-42") == digest
    assert event["tenant_id"] == digest
    assert event["d"] == [{"tenant_id": digest}]
    assert event["note"] == f"tenant_id='{digest}' ok"
    assert "t-42" not in str(event)


def test_missing_tenant_stays_visible() -> None:
    event = _capture(tenant_id=None, note="tenant_id=None")
    assert event["tenant_id"] is None
    assert event["note"] == "tenant_id=None"


def test_query_is_dropped_at_any_depth() -> None:
    event = _capture(query="my divorce", d={"query": "my divorce", "n": 1})
    assert "query" not in event
    assert event["d"] == {"n": 1}


@pytest.mark.parametrize("key", ["question", "content"])
def test_user_text_keys_are_dropped(key: str) -> None:
    assert key not in _capture(**{key: "my divorce"})


@pytest.mark.parametrize("key", ["password", "api_key", "LLM_API_KEY", "access_token", "secret"])
def test_secret_fields_are_redacted(key: str) -> None:
    assert _capture(d={key: "v"})["d"] == {key: "[redacted]"}


def test_secrets_of_the_environment_are_redacted_in_text(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("QDRANT_API_KEY", "qdrant-0123456789")
    monkeypatch.setenv("REDIS_PASSWORD", "short")
    event = _capture(note="got qdrant-0123456789, Authorization: Bearer abc.def short")
    assert event["note"] == "got [redacted], Authorization: Bearer [redacted] short"


def test_unknown_object_is_cleaned_as_text() -> None:
    assert _capture(v=ValueError("anna@example.com"))["v"] == "***@example.com"


def test_exception_keeps_frames_and_classes_but_no_message(lines: Lines) -> None:
    try:
        try:
            raise KeyError("my divorce")
        except KeyError as inner:
            raise ValueError("secret text") from inner
    except ValueError:
        logging.getLogger("a").exception("save failed")
    (line,) = lines()
    text = str(line["exception"])
    assert "test_logging.py" in text
    assert "builtins.ValueError\ncaused by:" in text
    assert text.endswith("builtins.KeyError")
    assert "exc_info" not in line


def test_exception_instance_and_empty_exc_info() -> None:
    assert _capture(exc_info=ValueError("x"))["exception"] == "builtins.ValueError"
    assert "exception" not in _capture(exc_info=True)


def test_suppressed_context_is_not_described() -> None:
    try:
        try:
            raise KeyError("a")
        except KeyError:
            raise ValueError("b") from None
    except ValueError as exc:
        event = _capture(exc_info=exc)
    assert "KeyError" not in str(event["exception"])


def test_http_client_urls_are_not_logged(lines: Lines) -> None:
    logging.getLogger("httpx").info("HTTP Request: GET https://x/?query=my+divorce")
    assert lines() == []


def test_console_handler_of_another_logger_gets_the_formatter(lines: Lines) -> None:
    logger = logging.getLogger("library.with.handler")
    logger.propagate = False
    logger.addHandler(logging.StreamHandler())
    try:
        configure_logging()
        logger.error("for anna@example.com")
    finally:
        logger.handlers.clear()
        logger.propagate = True
    (line,) = lines()
    assert line["event"] == "for ***@example.com"


# --- Celery ---------------------------------------------------------------------------


def test_task_log_has_the_task_id(lines: Lines) -> None:
    @celery_app.app.task(name="test.logging")
    def log_inside() -> None:
        logging.getLogger("in.task").info("inside")

    log_inside.apply(task_id="task-1")  # pyright: ignore[reportFunctionMemberAccess]
    logging.getLogger("in.task").info("after")
    inside, after = (line for line in lines() if line["logger"] == "in.task")
    assert inside["task_id"] == "task-1"
    assert "task_id" not in after


def test_task_values_and_error_message_are_not_logged(lines: Lines) -> None:
    @celery_app.app.task(name="test.failing")
    def failing(source: str, tenant_id: str) -> None:
        raise ValueError(source)

    failing.apply(args=("doc-9",), kwargs={"tenant_id": "t-42"}, task_id="task-2")  # pyright: ignore[reportFunctionMemberAccess]
    (line,) = (line for line in lines() if line["logger"] == "celery.app.trace")
    assert line["event"] == "Task test.failing[task-2] raised unexpected: ValueError"
    assert line["task_id"] == "task-2"
    assert "ValueError" in str(line["exception"])
    for secret in ("doc-9", "t-42"):
        assert secret not in json.dumps(line)


@pytest.mark.parametrize(
    ("exc", "shown"), [("FetchTransportError('x secret')", "FetchTransportError"), ("(?)", "str")]
)
def test_retry_line_keeps_the_class_name(lines: Lines, exc: str, shown: str) -> None:
    context = {"id": "task-3", "name": "n", "exc": exc}
    logging.getLogger("celery.app.trace").info("Task %(name)s retry: %(exc)s", context)
    (line,) = lines()
    assert line["event"] == f"Task n retry: {shown}"


def test_worker_logging_is_ours() -> None:
    results = signals.setup_logging.send(sender=None, loglevel=logging.WARNING)
    assert [result for _, result in results] == [None]
    root = logging.getLogger()
    assert logging_setup._handler in root.handlers
    assert root.level == logging.WARNING
