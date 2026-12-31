"""Probes of the model servers: status classes, refused settings and no leak."""

from __future__ import annotations

import logging
from collections.abc import Callable

import httpx
import pytest

from core import health as health_mod
from core.health import health, model_probes

SECRET = "s3cr3t-model-key"  # noqa: S105 - test data
HOST = "models.internal"


@pytest.fixture(autouse=True)
def _env(monkeypatch: pytest.MonkeyPatch) -> None:
    values = {
        "EMBEDDING_BASE_URL": f"https://{HOST}/v1/",
        "EMBEDDING_API_KEY": SECRET,
        "EMBEDDING_MODEL": "embed",
        "LLM_BASE_URL": f"https://llm.{HOST}/v1",
        "LLM_API_KEY": SECRET,
        "LLM_MODEL": "writer",
        "LAW_ANSWERS_WRITTEN": "true",
        "MODEL_HOST_ALLOWLIST": "",
        "MODEL_CA_BUNDLE": "",
    }
    for name in ("MODEL", "BASE_URL", "API_KEY"):
        monkeypatch.delenv(f"LLM_{name}_LEGAL_RESEARCH", raising=False)
    for name, value in values.items():
        monkeypatch.setenv(name, value)


def _serve(
    monkeypatch: pytest.MonkeyPatch, handler: Callable[[httpx.Request], httpx.Response]
) -> list[httpx.Request]:
    asked: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        asked.append(request)
        return handler(request)

    monkeypatch.setattr(
        health_mod, "deadline_transport", lambda ca_bundle: httpx.MockTransport(answer)
    )
    return asked


@pytest.mark.parametrize(
    ("status", "state"),
    [
        (200, "up"),
        (403, "up"),
        (404, "up"),
        (405, "up"),
        (302, "down"),
        (401, "down"),
        (429, "down"),
        (500, "down"),
    ],
)
def test_status_of_the_answer(monkeypatch: pytest.MonkeyPatch, status: int, state: str) -> None:
    _serve(monkeypatch, lambda request: httpx.Response(status))
    result = health(model_probes())
    assert result["embedding"] == state
    assert result["llm"] == state


def test_asks_for_the_model_list_with_the_key(monkeypatch: pytest.MonkeyPatch) -> None:
    asked = _serve(monkeypatch, lambda request: httpx.Response(200))
    health(model_probes())
    assert sorted(str(r.url) for r in asked) == [
        f"https://llm.{HOST}/v1/models",
        f"https://{HOST}/v1/models",
    ]
    assert {(r.method, r.headers["Authorization"]) for r in asked} == {("GET", f"Bearer {SECRET}")}


def test_no_key_sends_no_header(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("EMBEDDING_API_KEY", "")
    monkeypatch.setenv("LAW_ANSWERS_WRITTEN", "false")
    asked = _serve(monkeypatch, lambda request: httpx.Response(200))
    assert health(model_probes()) == {"embedding": "up", "status": "ok"}
    assert "Authorization" not in asked[0].headers


@pytest.mark.parametrize(
    ("name", "value", "down"),
    [
        ("EMBEDDING_BASE_URL", "not-a-url", "embedding"),
        ("EMBEDDING_BASE_URL", f"http://{HOST}/v1", "embedding"),  # a key over plain http
        ("EMBEDDING_MODEL", "", "embedding"),
        ("MODEL_HOST_ALLOWLIST", f"llm.{HOST}", "embedding"),
        ("LLM_BASE_URL", f"http://{HOST}/v1", "llm"),
        ("LLM_MODEL", "", "llm"),
    ],
)
def test_a_refused_setting_is_down_and_nothing_is_sent_there(
    monkeypatch: pytest.MonkeyPatch, name: str, value: str, down: str
) -> None:
    monkeypatch.setenv(name, value)
    asked = _serve(monkeypatch, lambda request: httpx.Response(200))
    result = health(model_probes())
    assert result[down] == "down"
    assert len(asked) == 1


def test_no_address_or_key_in_the_result_or_the_log(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError(f"{request.url} {SECRET}")

    _serve(monkeypatch, refuse)
    with caplog.at_level(logging.WARNING):
        result = health(model_probes())
    assert result == {"embedding": "down", "llm": "down", "status": "degraded"}
    assert SECRET not in caplog.text
    assert HOST not in caplog.text
