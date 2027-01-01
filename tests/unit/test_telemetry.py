"""Spans and health metrics: what leaves the process, and what never does."""

from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from opentelemetry.sdk.metrics.export import InMemoryMetricReader
from opentelemetry.sdk.trace import ReadableSpan
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter
from opentelemetry.trace import StatusCode

from core.documents import DocumentFilters
from core.observability import telemetry
from core.observability.logging_setup import hash_tenant_id
from core.search.errors import SearchUnavailableError
from core.search.hybrid import HybridSearch
from core.security import tenant_context
from tasks import celery_app
from tasks import telemetry as worker

ENDPOINT = "OTEL_EXPORTER_OTLP_ENDPOINT"


@pytest.fixture(autouse=True)
def off_after(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.delenv(ENDPOINT, raising=False)
    telemetry.shutdown_telemetry()
    yield
    telemetry.shutdown_telemetry()


@pytest.fixture
def exporter() -> InMemorySpanExporter:
    memory = InMemorySpanExporter()
    telemetry._use_traces(memory)
    return memory


def _finished(exporter: InMemorySpanExporter) -> tuple[ReadableSpan, ...]:
    assert telemetry._tracer_provider is not None
    telemetry._tracer_provider.force_flush()
    return exporter.get_finished_spans()


def test_empty_endpoint_is_off() -> None:
    assert not telemetry.configure_telemetry()
    assert not telemetry.start_health_metrics(dict)
    with telemetry.span("test.span") as current:
        assert not current.is_recording()


def test_endpoint_starts_each_export_once(monkeypatch: pytest.MonkeyPatch) -> None:
    urls: list[str] = []

    class Exporter(InMemorySpanExporter):
        def __init__(self, endpoint: str, timeout: float) -> None:
            super().__init__()
            urls.append(endpoint)

    monkeypatch.setenv(ENDPOINT, "http://alloy:4318/")
    monkeypatch.setattr(telemetry, "OTLPSpanExporter", Exporter)
    assert telemetry.configure_telemetry()
    assert telemetry.configure_telemetry()
    assert urls == ["http://alloy:4318/v1/traces"]


def test_health_export_starts_once(monkeypatch: pytest.MonkeyPatch) -> None:
    made: list[dict[str, object]] = []
    reader = InMemoryMetricReader()

    monkeypatch.setenv(ENDPOINT, "http://alloy:4318")
    monkeypatch.setattr(telemetry, "OTLPMetricExporter", lambda **kw: made.append(kw))
    monkeypatch.setattr(telemetry, "PeriodicExportingMetricReader", lambda *_a, **_kw: reader)
    assert telemetry.start_health_metrics(dict)
    assert telemetry.start_health_metrics(dict)
    assert [m["endpoint"] for m in made] == ["http://alloy:4318/v1/metrics"]


def test_span_carries_the_service_name_and_allowed_attributes(
    exporter: InMemorySpanExporter,
) -> None:
    with telemetry.span("test.span", {"search.hits": 3, "query": "rozwód", "user_id": "u-1"}):
        pass
    (span,) = _finished(exporter)
    assert span.name == "test.span"
    assert span.resource.attributes["service.name"] == "law-by-ai"
    assert dict(span.attributes or {}) == {"search.hits": 3}


def test_tenant_is_hashed_and_cannot_be_passed_raw(exporter: InMemorySpanExporter) -> None:
    with telemetry.span("a", {"tenant_id": "t-42"}):
        pass
    with telemetry.span("b", {"tenant": "t-42"}):
        pass
    first, second = _finished(exporter)
    assert dict(first.attributes or {}) == {"tenant": hash_tenant_id("t-42")}
    assert not second.attributes


def test_error_keeps_the_class_and_not_the_message(exporter: InMemorySpanExporter) -> None:
    with pytest.raises(ValueError, match="rozwód"), telemetry.span("a"):
        raise ValueError("rozwód")
    (span,) = _finished(exporter)
    assert span.status.status_code is StatusCode.ERROR
    assert dict(span.attributes or {}) == {"error.type": "ValueError"}
    assert not span.events
    assert "rozwód" not in span.to_json()


def test_failing_shutdown_is_only_logged(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail() -> None:
        raise RuntimeError("private")

    monkeypatch.setattr(telemetry, "_meter_provider", SimpleNamespace(shutdown=fail))
    monkeypatch.setattr(telemetry, "_health_pid", os.getpid())
    telemetry.shutdown_telemetry()
    assert "telemetry shutdown failed: RuntimeError" in caplog.text


# --- search -----------------------------------------------------------------------------


class _Down:
    """Both sources of the search, always down."""

    def __getattr__(self, _name: str) -> Any:
        def fail(*_args: object, **_kwargs: object) -> None:
            raise SearchUnavailableError("down")

        return fail


class _Empty:
    def text_ranking(self, *_args: object) -> list[str]:
        return []

    def embed_query(self, _query: str) -> list[float]:
        return [0.0]

    def nearest(self, *_args: object, **_kwargs: object) -> list[object]:
        return []


def _search(part: Any) -> HybridSearch:
    return HybridSearch(part, part, part, 0.5, foreign_min_similarity=0.72)


def test_search_span_has_no_query_and_no_raw_tenant(exporter: InMemorySpanExporter) -> None:
    with tenant_context("t-42"):
        _search(_Empty()).search("rozwód", filters=DocumentFilters(area="family"))
    (span,) = _finished(exporter)
    assert span.name == "search"
    assert dict(span.attributes or {}) == {"tenant": hash_tenant_id("t-42"), "search.hits": 0}
    assert "rozw" not in span.to_json()
    assert "t-42" not in span.to_json()


def test_failed_search_marks_the_span(exporter: InMemorySpanExporter) -> None:
    with pytest.raises(SearchUnavailableError):
        _search(_Down()).search("rozwód")
    (span,) = _finished(exporter)
    assert span.status.status_code is StatusCode.ERROR
    assert (span.attributes or {})["error.type"] == "SearchUnavailableError"


# --- worker -----------------------------------------------------------------------------


@celery_app.app.task(name="test.telemetry")
def _run(text: str) -> str:
    if text == "fail":
        raise ValueError("private")
    return text


def test_task_run_gives_one_span(exporter: InMemorySpanExporter) -> None:
    _run.apply(args=("private",), headers={"tenant_id": "t-42"})  # type: ignore[attr-defined]
    (span,) = _finished(exporter)
    assert span.name == "task.run"
    assert dict(span.attributes or {}) == {
        "task.name": "test.telemetry",
        "task.state": "SUCCESS",
        "tenant": hash_tenant_id("t-42"),
    }
    assert not worker._spans


def test_failed_task_has_the_error_class(exporter: InMemorySpanExporter) -> None:
    _run.apply(args=("fail",))  # type: ignore[attr-defined]
    (span,) = _finished(exporter)
    attributes = span.attributes or {}
    assert attributes["task.state"] == "FAILURE"
    assert attributes["error.type"] == "ValueError"
    assert "private" not in span.to_json()


def test_end_without_a_start_is_ignored() -> None:
    worker._end_span(task_id="unknown", state="SUCCESS")


def test_health_gauge_has_one_point_per_service() -> None:
    reader = InMemoryMetricReader()
    telemetry._use_health(lambda: {"postgres": True, "redis": False}, reader)
    data = reader.get_metrics_data()
    assert data is not None
    (metric,) = data.resource_metrics[0].scope_metrics[0].metrics
    assert metric.name == telemetry.HEALTH_METRIC
    points = {str((p.attributes or {})["service"]): p.value for p in metric.data.data_points}  # type: ignore[union-attr]
    assert points == {"postgres": 1, "redis": 0}
    assert all(set(p.attributes or {}) == {"service"} for p in metric.data.data_points)


def test_service_health_names_every_running_service(monkeypatch: pytest.MonkeyPatch) -> None:
    asked: list[str] = []

    def get(url: str, **_: object) -> httpx.Response:
        asked.append(url)
        if "s3" in url:
            raise httpx.ConnectError("private")
        return httpx.Response(200)

    monkeypatch.setenv("MINIO_ENDPOINT", "s3:8333")
    monkeypatch.setenv("MINIO_SECURE", "false")
    monkeypatch.setenv("APP_HEALTH_URL", "http://app:8501/_stcore/health")
    monkeypatch.setattr(
        worker, "health", lambda: {"postgres": "up", "redis": "down", "status": "x"}
    )
    monkeypatch.setattr(worker.httpx, "get", get)
    assert worker.service_health() == {
        "postgres": True,
        "redis": False,
        "s3": False,
        "app": True,
        "celery-worker": True,
    }
    assert asked == ["http://s3:8333/healthz", "http://app:8501/_stcore/health"]
    monkeypatch.delenv("APP_HEALTH_URL")
    monkeypatch.setenv("MINIO_SECURE", "true")
    assert "app" not in worker.service_health()
    assert asked[2:] == ["https://s3:8333/healthz"]


# Runs in its own process, because it forks. Each export writes one line with its process.
FORK_CODE = """
import os, sys, time
from opentelemetry.sdk.metrics.export import MetricExportResult
from core.observability import telemetry

class Exporter(telemetry.OTLPMetricExporter):
    def export(self, metrics_data, *args, **kwargs):
        print("parent" if os.getpid() == parent else "child", flush=True)
        return MetricExportResult.SUCCESS

parent = os.getpid()
telemetry.OTLPMetricExporter = Exporter
telemetry.HEALTH_INTERVAL_MS = 50
telemetry.start_health_metrics(lambda: {"postgres": True})
child = os.fork()
time.sleep(0.5)
telemetry.shutdown_telemetry()
if child:
    os.waitpid(child, 0)
os._exit(0)
"""


def test_a_forked_child_exports_no_health() -> None:
    """Celery forks a new child when one dies, after the export has started."""
    src = str(Path(telemetry.__file__).resolve().parents[2])
    result = subprocess.run(  # noqa: S603 - fixed argv: this interpreter and a constant script
        [sys.executable, "-c", FORK_CODE],
        env=os.environ | {ENDPOINT: "http://127.0.0.1:1", "PYTHONPATH": src},
        capture_output=True,
        text=True,
        timeout=60,
        check=True,
    )
    assert set(result.stdout.split()) == {"parent"}, result.stderr


def test_worker_signals_do_nothing_when_off() -> None:
    worker._start_health()
    worker._start_traces()
    worker._stop()
    assert telemetry._meter_provider is None
    assert telemetry._tracer_provider is None
