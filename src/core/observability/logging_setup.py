"""JSON logs with personal data removed at the source (ADR-0005).

``configure_logging`` sends every record of the process, from the standard ``logging``
module and from structlog, through one formatter. Each record becomes one JSON line with
``event``, ``level``, ``logger`` and ``timestamp``, plus the request or task id bound in
the context.

The formatter removes values, whoever logged them:

- the local part of an email address becomes ``***``;
- a ``tenant_id`` becomes 12 characters of its SHA-256;
- the keys ``query``, ``question`` and ``content`` are dropped, and so are the arguments
  and results of Celery tasks;
- passwords, keys and tokens become ``[redacted]``: by the name of the field, after
  ``Bearer``, and every value of a secret environment variable of this process;
- an exception keeps its class names and stack frames and loses its message, because a
  database error message holds the statement parameters.

The tenant hash hides a tenant from a reader of the logs. It is not secret: a person who
knows a tenant id can compute its hash.
"""

from __future__ import annotations

import copy
import hashlib
import logging
import os
import re
import sys
import traceback
from collections.abc import Iterable, Mapping
from typing import TextIO, cast
from uuid import uuid4

import structlog
from structlog.typing import EventDict, Processor, WrappedLogger

__all__ = [
    "PROCESSORS",
    "bind_request_id",
    "bind_task_id",
    "configure_logging",
    "hash_tenant_id",
    "unbind_task_id",
]

REDACTED = "[redacted]"
TENANT_HASH_CHARS = 12  # enough to tell tenants apart, short enough to read

# ADR-0005: no query text and no document content in telemetry.
_DROPPED_KEYS = frozenset({"query", "question", "content"})
_FORMATTER_KEYS = frozenset({"_record", "_from_structlog"})  # removed before rendering
_HTTP_LOGGERS = ("httpx", "httpcore")  # INFO lines hold full request URLs with their query

# The lookbehind starts a match only at the first character of a word, so the search stays
# linear on a long text. ``:`` and ``/`` end the word: the password of a URL is masked too.
_WORD = r"[^\s@\"'<>=:/,;()\[\]{}]"
_EMAIL = re.compile(rf"(?<!{_WORD}){_WORD}+@(?=\w)")
_EMAIL_FIELD = re.compile(r"\bemail=[^\s@]+(?=\s|$)")  # typed at the login, not an address
_TENANT_FIELD = re.compile(r"(tenant_id['\"]?\s*[=:]\s*['\"]?)(?!None\b|null\b)([A-Za-z0-9_-]+)")
_SECRET_NAME = re.compile(r"(password|secret|token|api_?key|cookie_key|authorization)$", re.I)
_BEARER = re.compile(r"(\bBearer\s+)\S+", re.I)
_MIN_SECRET_CHARS = 8  # a shorter value could be a normal word and garble the logs
_CLASS_NAME = re.compile(r"[A-Za-z_][\w.]*")


def hash_tenant_id(tenant_id: str) -> str:
    """Return the form of *tenant_id* that may appear in logs and telemetry."""
    return hashlib.sha256(tenant_id.encode()).hexdigest()[:TENANT_HASH_CHARS]


def _env_secrets() -> tuple[str, ...]:
    """Return the values of the secret environment variables, the longest first."""
    values = {
        value
        for name, value in os.environ.items()
        if _SECRET_NAME.search(name) and len(value) >= _MIN_SECRET_CHARS
    }
    return tuple(sorted(values, key=len, reverse=True))


def _clean_text(text: str) -> str:
    for secret in _secrets:
        if secret in text:
            text = text.replace(secret, REDACTED)
    text = _BEARER.sub(rf"\1{REDACTED}", text)
    if "@" in text:
        text = _EMAIL.sub("***@", text)
    if "email=" in text:
        text = _EMAIL_FIELD.sub(f"email={REDACTED}", text)
    if "tenant_id" in text:
        text = _TENANT_FIELD.sub(lambda m: m[1] + hash_tenant_id(m[2]), text)
    return text


def _clean_item(key: str, value: object) -> object:
    if value is None:
        return None
    if key == "tenant_id":
        return hash_tenant_id(str(value))
    if _SECRET_NAME.search(key):
        return REDACTED
    if key == "email" and "@" not in str(value):
        return REDACTED
    return _clean(value)


def _clean(value: object) -> object:
    """Return *value* as plain JSON data without personal data, at any depth."""
    if value is None or isinstance(value, bool | int | float):
        return value
    if isinstance(value, Mapping):
        items = cast("Mapping[object, object]", value).items()
        return {
            _clean_text(str(key)): _clean_item(str(key), item)
            for key, item in items
            if str(key) not in _DROPPED_KEYS
        }
    if isinstance(value, list | tuple | set | frozenset):
        return [_clean(item) for item in cast("Iterable[object]", value)]
    return _clean_text(str(value))


def _scrub(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """Remove personal data from every field of the event."""
    return {
        key: value if key in _FORMATTER_KEYS else _clean_item(key, value)
        for key, value in event_dict.items()
        if key not in _DROPPED_KEYS
    }


def _current_exception(exc_info: object) -> BaseException | None:
    """Return the exception behind any form of ``exc_info``."""
    if isinstance(exc_info, tuple):
        exc_info = cast("tuple[object, ...]", exc_info)[1]
    elif exc_info is True:
        exc_info = sys.exc_info()[1]
    return exc_info if isinstance(exc_info, BaseException) else None


def _describe(exc: BaseException) -> str:
    """Return the stack frames and class names of *exc* and its causes, without messages."""
    parts: list[str] = []
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        cls = type(current)
        frames = "".join(traceback.format_tb(current.__traceback__))
        parts.append(f"{frames}{cls.__module__}.{cls.__qualname__}")
        current = current.__cause__ or (
            None if current.__suppress_context__ else current.__context__
        )
    return "\ncaused by:\n".join(parts)


def _exception(_logger: WrappedLogger, _method: str, event_dict: EventDict) -> EventDict:
    """Replace ``exc_info`` with the text of the exception, without its message."""
    exc = _current_exception(event_dict.pop("exc_info", None))
    if exc is not None:
        event_dict["exception"] = _describe(exc)
    return event_dict


# Applied to every event, in this order, before the JSON renderer.
PROCESSORS: tuple[Processor, ...] = (
    structlog.contextvars.merge_contextvars,
    structlog.stdlib.add_logger_name,
    structlog.stdlib.add_log_level,
    structlog.stdlib.ExtraAdder(),
    structlog.processors.TimeStamper(fmt="iso", utc=True),
    _exception,
    _scrub,
)


def _prepare(record: logging.LogRecord) -> logging.LogRecord:
    """Return a copy of *record* without values that hide personal data in free text.

    Another handler may have stored the finished text on the record; it is not a field of
    the event. Celery puts the arguments, the result and the error of a task in the message
    and again in ``record.data``: only the class name of the error stays. Its parent process
    logs with no bound context, so the task id moves to its own field.
    """
    clean = copy.copy(record)
    for leftover in ("message", "asctime"):
        clean.__dict__.pop(leftover, None)
    args = record.args
    if not (record.name.startswith("celery.") and isinstance(args, Mapping) and "id" in args):
        return clean
    values = dict(args)
    for key in ("args", "kwargs", "return_value", "traceback"):
        values[key] = REDACTED
    if "exc" in values:
        error = values["exc"]
        name = _CLASS_NAME.match(error) if isinstance(error, str) else None
        values["exc"] = name[0] if name else type(error).__qualname__
    clean.args = values
    clean.__dict__.pop("data", None)
    clean.__dict__["task_id"] = args["id"]
    return clean


class _JsonHandler(logging.StreamHandler[TextIO]):
    """Writes to the current ``sys.stderr``, also after something replaced it."""

    def __init__(self) -> None:
        logging.Handler.__init__(self)

    @property
    def stream(self) -> TextIO:  # type: ignore[override]
        return sys.stderr


def _formatter() -> logging.Formatter:
    return structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=PROCESSORS,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.JSONRenderer(),
        ],
    )


_secrets: tuple[str, ...] = ()
_handler: logging.Handler = _JsonHandler()
_handler.setFormatter(_formatter())
_handler.addFilter(_prepare)


def _adopt_other_loggers() -> None:
    """Give our formatter to console handlers that libraries put on their own loggers.

    Streamlit does this and stops propagation, so the root handler never sees those records.
    """
    for logger in list(logging.root.manager.loggerDict.values()):
        for handler in getattr(logger, "handlers", ()):
            if (
                type(handler) is logging.StreamHandler
                and handler.formatter is not _handler.formatter
            ):
                handler.setFormatter(_handler.formatter)
                handler.addFilter(_prepare)


def configure_logging(level: int = logging.INFO) -> None:
    """Send all logs of this process to stderr as JSON. Safe to call again at any time."""
    global _secrets
    _secrets = _env_secrets()
    root = logging.getLogger()
    if _handler not in root.handlers:
        root.addHandler(_handler)
        root.setLevel(level)
    for name in _HTTP_LOGGERS:
        logging.getLogger(name).setLevel(logging.WARNING)
    _adopt_other_loggers()
    structlog.configure(
        processors=[
            structlog.stdlib.filter_by_level,
            *PROCESSORS,
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
    )


def bind_request_id() -> str:
    """Start a new request: drop the context of the last one and bind a fresh id."""
    request_id = uuid4().hex
    structlog.contextvars.clear_contextvars()
    structlog.contextvars.bind_contextvars(request_id=request_id)
    return request_id


def bind_task_id(task_id: str) -> None:
    """Add *task_id* to every record until ``unbind_task_id``."""
    structlog.contextvars.bind_contextvars(task_id=task_id)


def unbind_task_id() -> None:
    """Stop adding the task id."""
    structlog.contextvars.unbind_contextvars("task_id")
