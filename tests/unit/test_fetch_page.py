"""Streamlit fetch page: role guard, submit, task status (no broker, no database)."""

from __future__ import annotations

import ast
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, PropertyMock, patch

import pytest
from celery.backends.asynchronous import E_RETRY_LIMIT_EXCEEDED
from kombu.exceptions import OperationalError
from redis.exceptions import ConnectionError as RedisConnectionError
from streamlit.testing.v1 import AppTest

from agents.fetch.sources import SOURCES
from core.source_url import upload_url
from core.upload import MAX_UPLOAD_BYTES, digest_of
from tasks.celery_app import FETCH_DOCUMENT

PAGE = str(Path(__file__).resolve().parents[2] / "src" / "ui" / "views" / "fetch.py")
EID = "DU/2024/1"


@pytest.fixture
def send_task() -> Iterator[MagicMock]:
    with patch("tasks.celery_app.app.send_task") as mock:
        mock.return_value.id = "task-1"
        yield mock


@contextmanager
def _async_result(state: str, result: Any = None) -> Iterator[MagicMock]:
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        mock.return_value.state = state
        mock.return_value.result = result
        yield mock


@pytest.fixture
def pending() -> Iterator[MagicMock]:
    with _async_result("PENDING") as mock:
        yield mock


def _page(role: str | None) -> AppTest:
    at = AppTest.from_file(PAGE)
    if role is not None:
        at.session_state["user"] = {"role": role}
    return at.run()


def _submit(at: AppTest, external_id: str) -> AppTest:
    at.text_input[0].input(external_id)
    at.button[0].click()
    return at.run()


def _screen(at: AppTest) -> str:
    elements = [
        *at.markdown,
        *at.text,
        *at.code,
        *at.info,
        *at.success,
        *at.warning,
        *at.error,
        *at.caption,
    ]
    return " ".join([*(str(e.value) for e in elements), *(b.label for b in at.button)])


_text = _screen
SAVED = {"status": "saved", "document_id": 7, "source_url": "https://example.org/a"}
SAVED_TEXT = "Saved. Document id: 7. Source: https://example.org/a."
S, EXT_ID = "sejm_eli", "DU/2020/1"
OUTAGE = "Task queue is not available. Try again later."
NO_RESULT = "No result yet. The task may have expired. Press Refresh status or fetch again."


def _status_page(started_ago: float, stopped: bool = False) -> AppTest:
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin"}
    at.session_state["fetch_task_id"] = "task-1"
    at.session_state["fetch_started_at"] = time.monotonic() - started_ago
    at.session_state["fetch_poll_stopped"] = stopped
    return at


def _failure_exc(name: str, message: str = "http://internal-host/x") -> Exception:
    return type(name, (Exception,), {})(message)


def _retry_buttons(at: AppTest) -> list[Any]:
    return [b for b in at.button if b.label == "Retry"]


def test_admin_submit_sends_task_with_source_and_id(
    send_task: MagicMock, pending: MagicMock
) -> None:
    at = _submit(_page("admin"), f"  {EID}  ")
    send_task.assert_called_once_with(FETCH_DOCUMENT, args=[SOURCES.names()[0], EID])
    assert at.session_state["fetch_task_id"] == "task-1"


def test_submit_sends_tenant_header_when_session_has_a_tenant(
    send_task: MagicMock, pending: MagicMock
) -> None:
    with patch("core.security.tenant.get_current_tenant", lambda: "tenant-a"):
        _submit(_page("admin"), EID)
    send_task.assert_called_once_with(
        FETCH_DOCUMENT, args=[SOURCES.names()[0], EID], headers={"tenant_id": "tenant-a"}
    )


def test_broker_down_shows_one_error_and_stores_no_task_id(send_task: MagicMock) -> None:
    send_task.side_effect = OperationalError("broker down")
    at = _submit(_page("admin"), EID)
    assert len(at.error) == 1
    assert "fetch_task_id" not in at.session_state


@pytest.mark.parametrize(
    ("error", "message"),
    [
        (RedisConnectionError("backend down"), "Task queue is not available. Try again later."),
        (
            RuntimeError(E_RETRY_LIMIT_EXCEEDED),
            "Task result store is not reachable. Restart the Celery services.",
        ),
    ],
)
def test_backend_down_on_submit_shows_one_error_and_stores_no_task_id(
    send_task: MagicMock, error: Exception, message: str
) -> None:
    send_task.side_effect = error
    at = _submit(_page("admin"), EID)
    assert [e.value for e in at.error] == [message]
    assert "fetch_task_id" not in at.session_state


def test_other_runtime_error_from_send_task_propagates(send_task: MagicMock) -> None:
    send_task.side_effect = RuntimeError("unrelated bug")
    at = _submit(_page("admin"), EID)
    assert at.exception
    assert "unrelated bug" not in at.exception[0].message
    assert len(at.error) == 0
    assert "fetch_task_id" not in at.session_state


def test_backend_down_on_status_shows_error_and_keeps_refresh(send_task: MagicMock) -> None:
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        type(mock.return_value).state = PropertyMock(
            side_effect=RedisConnectionError("backend down")
        )
        at = _submit(_page("admin"), EID)
    assert [e.value for e in at.error] == ["Task status is not available. Try again later."]
    assert "task-1" in _text(at)
    assert any(b.label == "Refresh status" for b in at.button)
    assert at.session_state["fetch_poll_stopped"] is False


def test_page_does_not_import_task_module() -> None:
    tree = ast.parse(Path(PAGE).read_text(encoding="utf-8"))
    modules = {n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
    modules |= {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
    assert "tasks.fetch" not in modules


@pytest.mark.parametrize("external_id", ["", "   "])
def test_blank_id_shows_error_and_does_not_call_task(
    send_task: MagicMock, external_id: str
) -> None:
    at = _submit(_page("admin"), external_id)
    assert len(at.error) == 1
    send_task.assert_not_called()


@pytest.mark.parametrize("role", ["user", None])
def test_non_admin_has_no_submit_button(send_task: MagicMock, role: str | None) -> None:
    at = _page(role)
    assert len(at.button) == 0
    assert len(at.warning) == 1
    send_task.assert_not_called()


@pytest.mark.parametrize(
    ("state", "result", "expected"),
    [
        ("PENDING", None, "PENDING"),
        ("SUCCESS", SAVED, SAVED_TEXT),
        ("SUCCESS", {"status": "skipped"}, "An admin rejected this document before."),
    ],
)
def test_status_shows_task_state_and_result_status(
    send_task: MagicMock, state: str, result: Any, expected: str
) -> None:
    with _async_result(state, result) as mock:
        at = _submit(_page("admin"), EID)
        mock.assert_called_with("task-1")
        mock.return_value.get.assert_not_called()
        assert "task-1" in _text(at)
        assert expected in _text(at)
        assert "PENDING" not in state or "Queued." in [i.value for i in at.info]


def test_invalid_result_shows_one_error(send_task: MagicMock) -> None:
    with _async_result("SUCCESS", {"status": "invalid", "external_id": "x"}):
        at = _submit(_page("admin"), EID)
    assert [e.value for e in at.error] == ["Invalid document id for this source."]


def test_unsupported_result_shows_one_error(send_task: MagicMock) -> None:
    with _async_result("SUCCESS", {"status": "unsupported", "external_id": "x"}):
        at = _submit(_page("admin"), EID)
    assert [e.value for e in at.error] == ["This source does not support fetch by id."]


def test_refresh_status_shows_new_state(send_task: MagicMock) -> None:
    with _async_result("PENDING") as mock:
        at = _submit(_page("admin"), EID)
        assert "PENDING" in _text(at)
        mock.return_value.state = "SUCCESS"
        mock.return_value.result = SAVED
        refresh = next(b for b in at.button if b.label == "Refresh status")
        at = refresh.click().run()
        assert "SUCCESS" in _text(at)
        assert SAVED_TEXT in [t.value for t in at.text]
        mock.return_value.get.assert_not_called()


_CLASSES = [
    ("DocumentNotFoundError", "The source has no such document."),
    ("FetchTransportError", "The source is not reachable."),
    ("RedirectNotAllowedError", "The source is not reachable."),
    ("ResponseTooLargeError", "The document is too large."),
    ("PayloadError", "The source sent data we cannot read."),
    ("SourceConfigError", "The source is not configured."),
]


@pytest.mark.parametrize(("name", "text"), _CLASSES)
def test_failure_shows_mapped_text_and_retry(name: str, text: str) -> None:
    at = _status_page(10)
    at.session_state["fetch_source"] = S
    at.session_state["fetch_external_id"] = EXT_ID
    with _async_result("FAILURE", _failure_exc(name)):
        at.run()
    assert [e.value for e in at.error] == [text]
    assert len(_retry_buttons(at)) == 1
    assert "internal-host" not in _screen(at)
    assert not at.exception


def test_failure_without_source_keys_hides_retry() -> None:
    at = _status_page(10)
    with _async_result("FAILURE", _failure_exc("FetchTransportError")):
        at.run()
    assert [e.value for e in at.error] == ["The source is not reachable."]
    assert _retry_buttons(at) == []
    assert at.session_state["fetch_poll_stopped"] is True


def test_revoked_shows_fetch_failed_without_retry() -> None:
    at = _status_page(10)
    at.session_state["fetch_source"] = S
    at.session_state["fetch_external_id"] = EXT_ID
    with _async_result("REVOKED"):
        at.run()
    assert [e.value for e in at.error] == ["Fetch failed."]
    assert _retry_buttons(at) == []
    assert at.session_state["fetch_poll_stopped"] is True


def test_skipped_text() -> None:
    at = _status_page(10)
    with _async_result("SUCCESS", {"status": "skipped"}):
        at.run()
    assert "An admin rejected this document before. It was not fetched again." in [
        t.value for t in at.text
    ]


def test_saved_text_shows_document_id() -> None:
    at = _status_page(10)
    with _async_result("SUCCESS", SAVED):
        at.run()
    assert SAVED_TEXT in [t.value for t in at.text]
    assert all("https://example.org/a" not in str(m.value) for m in at.markdown)
    assert at.session_state["fetch_poll_stopped"] is True


def test_saved_text_shows_the_title_as_plain_text() -> None:
    at = _status_page(10)
    with _async_result("SUCCESS", {**SAVED, "title": "**Ustawa** [x](https://evil.example)"}):
        at.run()
    shown = [str(t.value) for t in at.text]
    assert any("Saved: **Ustawa** [x](https://evil.example)." in text for text in shown)
    assert all("Ustawa" not in str(m.value) for m in at.markdown)


def test_saved_text_missing_fields() -> None:
    at = _status_page(10)
    with _async_result("SUCCESS", {"status": "saved"}):
        at.run()
    assert "Saved. Document id: (not given). Source: (not given)." in [t.value for t in at.text]


def test_pending_wait_texts_and_stop_flag() -> None:
    texts, flags = [], []
    for ago in (10, 45, 125):
        at = _status_page(ago)
        with _async_result("PENDING"):
            at.run()
        texts.append([i.value for i in at.info])
        flags.append(at.session_state["fetch_poll_stopped"])
    assert [t[0] for t in texts] == [
        "Queued.",
        "Waiting for a worker. If this lasts, the task may have expired.",
        NO_RESULT,
    ]
    assert all(len(t) == 1 for t in texts)
    assert flags == [False, False, True]


def test_outage_stops_at_125_seconds() -> None:
    at = _status_page(125)
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        type(mock.return_value).state = PropertyMock(side_effect=RedisConnectionError("down"))
        at.run()
    assert [e.value for e in at.error] == ["Task status is not available. Try again later."]
    assert at.session_state["fetch_task_id"] == "task-1"
    assert at.session_state["fetch_poll_stopped"] is True
    assert mock.call_count == 2


def test_retry_state_stops_at_125_seconds() -> None:
    at = _status_page(125)
    with _async_result("RETRY") as mock:
        at.run()
    assert len(at.error) == 0
    assert at.session_state["fetch_poll_stopped"] is True
    assert mock.call_count == 2


def test_non_final_state_keeps_polling_before_120_seconds() -> None:
    at = _status_page(10)
    with _async_result("RETRY") as mock:
        at.run()
    assert at.session_state["fetch_poll_stopped"] is False
    assert mock.call_count == 1


@pytest.mark.parametrize(
    ("state", "result", "ago"),
    [("SUCCESS", SAVED, 10), ("FAILURE", Exception("x"), 10), ("PENDING", None, 125)],
)
def test_stopped_after_success_and_failure(state: str, result: Any, ago: float) -> None:
    at = _status_page(ago)
    with _async_result(state, result) as mock:
        at.run()
        assert at.session_state["fetch_poll_stopped"] is True
        assert mock.call_count == 2
        at.run()
        assert mock.call_count == 3


def _two_tasks(mock: MagicMock) -> None:
    failed, queued = MagicMock(), MagicMock()
    failed.state, failed.result = "FAILURE", _failure_exc("FetchTransportError")
    queued.state, queued.result = "PENDING", None
    mock.side_effect = lambda task_id: {"task-1": failed, "task-2": queued}[task_id]


def _retry_page() -> AppTest:
    at = _status_page(10)
    at.session_state["fetch_source"] = S
    at.session_state["fetch_external_id"] = EXT_ID
    return at


def test_retry_sends_task_again_with_first_args(send_task: MagicMock) -> None:
    send_task.return_value.id = "task-2"
    at = _retry_page()
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        _two_tasks(mock)
        at.run()
        _retry_buttons(at)[0].click()
        at.run()
    send_task.assert_called_once_with(FETCH_DOCUMENT, args=[S, EXT_ID])
    assert at.session_state["fetch_task_id"] == "task-2"
    assert at.session_state["fetch_poll_stopped"] is False
    assert "Queued." in [i.value for i in at.info]


def test_retry_refused_for_user_role(send_task: MagicMock) -> None:
    at = _retry_page()
    at.session_state["user"] = {"role": "user"}
    at.session_state["fetch_retry"] = True
    at.run()
    send_task.assert_not_called()
    assert len(at.warning) == 1


def test_retry_queue_outage_keeps_old_task(send_task: MagicMock) -> None:
    send_task.side_effect = OperationalError("broker down")
    at = _retry_page()
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        _two_tasks(mock)
        at.run()
        _retry_buttons(at)[0].click()
        at.run()
    assert [e.value for e in at.error] == [OUTAGE]
    assert at.session_state["fetch_task_id"] == "task-1"
    assert "fetch_retry" not in at.session_state


def test_submit_queue_outage_with_old_task_shows_one_error(send_task: MagicMock) -> None:
    send_task.side_effect = OperationalError("broker down")
    at = _status_page(10)
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        _two_tasks(mock)
        at.run()
        at = _submit(at, EID)
    assert [e.value for e in at.error] == [OUTAGE]
    assert at.session_state["fetch_task_id"] == "task-1"


URL_MD = "https://example.org/a_b_c_*x*"


def test_source_url_with_markdown_characters_is_plain_text() -> None:
    """QA-017."""
    at = _status_page(10)
    with _async_result("SUCCESS", {**SAVED, "source_url": URL_MD}):
        at.run()
    assert f"Saved. Document id: 7. Source: {URL_MD}." in [t.value for t in at.text]
    assert all(URL_MD not in str(m.value) and "a_b_c" not in str(m.value) for m in at.markdown)
    assert all("a_b_c" not in str(e.value) for e in [*at.info, *at.error])


@pytest.mark.parametrize("state", ["PENDING", "SUCCESS"])
def test_no_retry_button_on_pending_and_success(state: str) -> None:
    """QA-032, QA-033."""
    at = _retry_page()
    with _async_result(state, SAVED if state == "SUCCESS" else None):
        at.run()
    assert _retry_buttons(at) == []


def test_new_submit_replaces_session_data_and_retry_uses_it(send_task: MagicMock) -> None:
    """QA-030."""
    send_task.return_value.id = "task-2"
    at = _retry_page()
    with _async_result("FAILURE", _failure_exc("FetchTransportError")):
        at.run()
        at = _submit(at, "DU/2021/5")
        send_task.assert_called_once_with(FETCH_DOCUMENT, args=[S, "DU/2021/5"])
        assert at.session_state["fetch_task_id"] == "task-2"
        assert at.session_state["fetch_external_id"] == "DU/2021/5"
        send_task.reset_mock()
        send_task.return_value.id = "task-3"
        _retry_buttons(at)[0].click()
        at.run()
    send_task.assert_called_once_with(FETCH_DOCUMENT, args=[S, "DU/2021/5"])


def test_two_fast_retry_clicks_queue_once(send_task: MagicMock) -> None:
    """QA-037."""
    send_task.return_value.id = "task-2"
    at = _retry_page()
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        _two_tasks(mock)
        at.run()
        button = _retry_buttons(at)[0]
        button.click()
        button.click()
        at.run()
    send_task.assert_called_once_with(FETCH_DOCUMENT, args=[S, EXT_ID])
    assert _retry_buttons(at) == []
    assert "Queued." in [i.value for i in at.info]


def test_retry_click_forces_full_app_rerun(send_task: MagicMock) -> None:
    """Dropping st.rerun(scope="app") from Retry must fail a test."""
    send_task.return_value.id = "task-2"
    at = _retry_page()
    with patch("tasks.celery_app.app.AsyncResult") as mock:
        _two_tasks(mock)
        at.run()
        with patch("streamlit.rerun") as rerun:
            _retry_buttons(at)[0].click()
            at.run()
    rerun.assert_called_with(scope="app")
    assert any(c.kwargs == {"scope": "app"} for c in rerun.call_args_list)


def test_missing_start_time_counts_as_zero_seconds() -> None:
    """QA-043."""
    at = AppTest.from_file(PAGE)
    at.session_state["user"] = {"role": "admin"}
    at.session_state["fetch_task_id"] = "task-1"
    with _async_result("PENDING"):
        at.run()
    assert [i.value for i in at.info] == ["Queued."]
    assert "fetch_poll_stopped" not in at.session_state
    assert time.monotonic() - at.session_state["fetch_started_at"] < 5


def test_started_state_at_60_seconds_shows_state_only_and_keeps_polling() -> None:
    """QA-046."""
    at = _status_page(60)
    with _async_result("STARTED") as mock:
        at.run()
    assert "STARTED" in _text(at)
    assert len(at.info) == 0
    assert len(at.error) == 0
    assert at.session_state["fetch_poll_stopped"] is False
    assert mock.call_count == 1


def test_started_state_stops_once_at_125_seconds() -> None:
    """QA-046: after 120 s the poll stops with one extra run, then no more."""
    at = _status_page(125)
    with _async_result("STARTED") as mock:
        at.run()
        assert mock.call_count == 2
        assert at.session_state["fetch_poll_stopped"] is True
        at.run()
        assert mock.call_count == 3


def test_outage_keeps_polling_until_120_seconds() -> None:
    """QA-041, QA-042: an outage alone never stops polling before 120 s."""
    at = _status_page(119)
    # Freeze the clock at 119 s: a slow machine must not push the run past 120 s.
    frozen = at.session_state["fetch_started_at"] + 119
    with (
        patch("time.monotonic", return_value=frozen),
        patch("tasks.celery_app.app.AsyncResult") as mock,
    ):
        type(mock.return_value).state = PropertyMock(side_effect=RedisConnectionError("down"))
        at.run()
    assert [e.value for e in at.error] == ["Task status is not available. Try again later."]
    assert at.session_state["fetch_poll_stopped"] is False
    assert mock.call_count == 1


def test_pending_read_crossing_120_seconds_shows_expired_text_and_stops() -> None:
    at = _status_page(118)
    offset = [0.0]
    real = time.monotonic

    def _state(_self: Any) -> str:
        offset[0] += 3
        return "PENDING"

    with (
        patch("time.monotonic", lambda: real() + offset[0]),
        patch("tasks.celery_app.app.AsyncResult") as mock,
    ):
        type(mock.return_value).state = property(_state)
        at.run()
    assert NO_RESULT in _text(at)
    assert at.session_state["fetch_poll_stopped"] is True


def test_outage_crossing_120_seconds_stops_polling() -> None:
    at = _status_page(118)
    offset = [0.0]
    real = time.monotonic

    def _state(_self: Any) -> str:
        offset[0] += 3
        raise RedisConnectionError("down")

    with (
        patch("time.monotonic", lambda: real() + offset[0]),
        patch("tasks.celery_app.app.AsyncResult") as mock,
    ):
        type(mock.return_value).state = property(_state)
        at.run()
    assert [e.value for e in at.error] == ["Task status is not available. Try again later."]
    assert at.session_state["fetch_poll_stopped"] is True


@pytest.mark.parametrize(
    "url",
    [
        "https://api.sejm.gov.pl/eli/acts/DU/2024/1",
        "https://eli.gov.pl/eli/DU/2024/1/ogl",
        "https://isap.sejm.gov.pl/isap.nsf/DocDetails.xsp?id=WDU20240000001",
    ],
)
def test_pasted_url_queues_the_document_id(
    send_task: MagicMock, pending: MagicMock, url: str
) -> None:
    at = _submit(_page("admin"), f" {url} ")
    send_task.assert_called_once_with(FETCH_DOCUMENT, args=["sejm_eli", EID])
    assert at.session_state["fetch_external_id"] == EID


def test_url_of_a_foreign_host_is_invalid_and_queues_nothing(send_task: MagicMock) -> None:
    at = _submit(_page("admin"), "https://evil.example/eli/acts/DU/2024/1")
    assert [e.value for e in at.error] == ["Invalid document id for this source."]
    send_task.assert_not_called()
    assert "evil.example" not in _screen(at)


def _submit_web(at: AppTest, address: str) -> AppTest:
    at.selectbox[0].set_value("web")
    return _submit(at, address)


def test_web_page_choice_queues_the_web_task(send_task: MagicMock, pending: MagicMock) -> None:
    at = _submit_web(_page("admin"), " https://example.pl/a#part ")
    send_task.assert_called_once_with("fetch_web_page", args=["https://example.pl/a"])
    assert at.session_state["fetch_source"] == "web"


def test_web_page_address_that_is_not_https_queues_nothing(send_task: MagicMock) -> None:
    at = _submit_web(_page("admin"), "http://example.pl/a")
    assert [e.value for e in at.error] == ["Enter an https address without a user name or port."]
    send_task.assert_not_called()


def _upload(at: AppTest, name: str = "pismo.txt", data: bytes = b"tekst") -> AppTest:
    at.file_uploader[0].set_value((name, data, "text/plain"))
    next(b for b in at.button if b.label == "Upload file").click()
    return at.run()


@pytest.fixture
def slot() -> Iterator[dict[str, MagicMock]]:
    with (
        patch("core.upload.put_upload", return_value=True) as put,
        patch("core.upload.release_upload") as free,
    ):
        yield {"put": put, "free": free}


def test_upload_queues_the_digest_not_the_bytes(
    send_task: MagicMock, pending: MagicMock, slot: dict[str, MagicMock]
) -> None:
    at = _upload(_page("admin"))

    slot["put"].assert_called_once_with(b"tekst")
    args, options = send_task.call_args
    assert args == ("save_upload",)
    assert options["args"] == ["pismo.txt", digest_of(b"tekst")]
    assert options["expires"] == 900
    assert "pismo" not in options["argsrepr"]
    slot["free"].assert_not_called()
    assert "Task `task-1`: **PENDING**" in _screen(at)


def test_upload_waits_for_the_slot(send_task: MagicMock, slot: dict[str, MagicMock]) -> None:
    slot["put"].return_value = False

    at = _upload(_page("admin"))

    assert "Another upload is waiting. Try again shortly." in _screen(at)
    send_task.assert_not_called()


def test_upload_frees_the_slot_when_the_send_fails(
    send_task: MagicMock, slot: dict[str, MagicMock]
) -> None:
    send_task.side_effect = OperationalError()

    at = _upload(_page("admin"))

    assert OUTAGE in _screen(at)
    slot["free"].assert_called_once_with(b"tekst")


def test_upload_reports_a_redis_outage(send_task: MagicMock, slot: dict[str, MagicMock]) -> None:
    slot["put"].side_effect = RedisConnectionError()

    slot["free"].side_effect = RedisConnectionError()
    assert OUTAGE in _screen(_upload(_page("admin")))

    # The reply to the SET may be lost, so the page frees its own bytes.
    slot["free"].assert_called_once_with(b"tekst")
    send_task.assert_not_called()


def test_upload_needs_a_file(send_task: MagicMock) -> None:
    at = _page("admin")
    next(b for b in at.button if b.label == "Upload file").click()

    assert "Choose a file first." in _screen(at.run())
    send_task.assert_not_called()


def test_a_failed_upload_offers_no_retry_of_an_earlier_fetch(
    send_task: MagicMock, slot: dict[str, MagicMock]
) -> None:
    with _async_result("FAILURE", RuntimeError("x")):
        at = _submit(_page("admin"), EID)
        assert "Retry" in [b.label for b in at.button]
        at = _upload(at)

    assert "Retry" not in [b.label for b in at.button]


def test_a_saved_upload_shows_no_address(send_task: MagicMock) -> None:
    url = upload_url("a" * 64)
    with _async_result("SUCCESS", {"status": "saved", "document_id": 7, "source_url": url}):
        at = _status_page(0)
        at.run()

    assert "Saved. Document id: 7. Source: uploaded file (no public link)." in _screen(at)


@pytest.mark.parametrize(
    ("name", "size", "text"),
    [
        ("page.html", 1, "This kind of file is not read."),
        ("big.txt", MAX_UPLOAD_BYTES + 1, "The file is larger than 2 MB."),
    ],
)
def test_upload_checks_the_file_itself(
    send_task: MagicMock, slot: dict[str, MagicMock], name: str, size: int, text: str
) -> None:
    # The widget has limits of its own, but they are not a control.
    with (
        patch("streamlit.file_uploader") as uploader,
        patch(
            "streamlit.form_submit_button", side_effect=lambda label, **_: label == "Upload file"
        ),
    ):
        uploader.return_value = MagicMock(size=size)
        uploader.return_value.name = name
        at = _page("admin")

    assert text in _screen(at)
    slot["put"].assert_not_called()


def test_upload_box_is_empty_after_a_queued_file(
    send_task: MagicMock, pending: MagicMock, slot: dict[str, MagicMock]
) -> None:
    at = _upload(_page("admin"))

    send_task.assert_called_once()
    assert at.file_uploader[0].value is None


def test_upload_box_keeps_the_file_when_nothing_is_queued(
    send_task: MagicMock, slot: dict[str, MagicMock]
) -> None:
    slot["put"].return_value = False

    at = _upload(_page("admin"))

    assert at.file_uploader[0].value is not None


def test_a_missing_id_is_said_below_its_field(send_task: MagicMock) -> None:
    at = _submit(_page("admin"), "  ")

    order = [getattr(n, "label", getattr(n, "value", None)) for n in at.main]
    field = order[order.index("Enter a document id.") - 1]
    assert field == "Document id or URL (for example DU/2024/1)"
    send_task.assert_not_called()
