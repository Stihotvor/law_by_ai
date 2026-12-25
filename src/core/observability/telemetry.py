"""OpenTelemetry traces and health metrics, sent to the local Grafana Alloy (ADR-0005).

An empty ``OTEL_EXPORTER_OTLP_ENDPOINT`` means off: every call here then does nothing.

Only the attributes in ``ALLOWED_ATTRIBUTES`` leave the process, so a question, a user id or
a document text cannot. ``tenant_id`` is replaced by its hash. An exception sets the error
class on the span, never its message.

Exporters run in threads, and threads do not survive a fork. Each process therefore calls
``configure_telemetry`` itself: the app on its first script run, a worker child after its fork.
"""

from __future__ import annotations

import logging
import os
import threading
from collections.abc import Callable, Generator, Iterable, Mapping
from contextlib import contextmanager

from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from opentelemetry.metrics import CallbackOptions, Observation
from opentelemetry.sdk.metrics import MeterProvider
from opentelemetry.sdk.metrics.export import MetricReader, PeriodicExportingMetricReader
from opentelemetry.sdk.resources import SERVICE_NAME, Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter
from opentelemetry.trace import NoOpTracer, Span, Status, StatusCode, Tracer

from config.settings import get_settings
from core.observability.logging_setup import hash_tenant_id

__all__ = [
    "ALLOWED_ATTRIBUTES",
    "HEALTH_METRIC",
    "configure_telemetry",
    "record_error",
    "set_attributes",
    "shutdown_telemetry",
    "span",
    "start_health_metrics",
    "start_span",
]

_log = logging.getLogger(__name__)

HEALTH_METRIC = "service.health"
HEALTH_INTERVAL_MS = 30_000  # two points a minute; one is always inside 60 s
EXPORT_TIMEOUT_S = 5  # a missing Alloy must not hold a thread for long

# ADR-0005: counts, states and names of our own code only.
ALLOWED_ATTRIBUTES = frozenset(
    {"error.type", "search.hits", "search.sources_down", "task.name", "task.state", "tenant"}
)

HealthSource = Callable[[], Mapping[str, bool]]
Scalar = str | int | float | bool

_lock = threading.Lock()
_tracer: Tracer = NoOpTracer()
_tracer_provider: TracerProvider | None = None
_meter_provider: MeterProvider | None = None
_health_pid: int | None = None  # the process that started the health export


def _resource() -> Resource:
    return Resource.create({SERVICE_NAME: get_settings().otel_service_name})


def _endpoint(signal: str) -> str | None:
    base = get_settings().otel_exporter_otlp_endpoint.rstrip("/")
    return f"{base}/v1/{signal}" if base else None


def _use_traces(exporter: SpanExporter) -> None:
    global _tracer, _tracer_provider
    _tracer_provider = TracerProvider(resource=_resource())
    _tracer_provider.add_span_processor(BatchSpanProcessor(exporter))
    _tracer = _tracer_provider.get_tracer("law_by_ai")


def configure_telemetry() -> bool:
    """Start the trace export of this process once; return False when it is off."""
    endpoint = _endpoint("traces")
    if endpoint is None:
        return False
    with _lock:
        if _tracer_provider is None:
            _use_traces(OTLPSpanExporter(endpoint=endpoint, timeout=EXPORT_TIMEOUT_S))
    return True


def _use_health(source: HealthSource, reader: MetricReader) -> None:
    global _meter_provider, _health_pid
    _health_pid = owner = os.getpid()

    def observe(_options: CallbackOptions) -> Iterable[Observation]:
        # The SDK restarts the export thread in each forked child. A Celery child that
        # replaces a dead one is forked after the start, and only the parent may report.
        if os.getpid() != owner:
            return
        for name, healthy in source().items():
            yield Observation(int(healthy), {"service": name})

    _meter_provider = MeterProvider(metric_readers=[reader], resource=_resource())
    _meter_provider.get_meter("law_by_ai").create_observable_gauge(
        HEALTH_METRIC, callbacks=[observe], description="1 when the service answers, else 0"
    )


def start_health_metrics(source: HealthSource) -> bool:
    """Export one gauge point per service of *source*, now and every 30 s."""
    endpoint = _endpoint("metrics")
    if endpoint is None:
        return False
    with _lock:
        if _meter_provider is None:
            exporter = OTLPMetricExporter(endpoint=endpoint, timeout=EXPORT_TIMEOUT_S)
            reader = PeriodicExportingMetricReader(
                exporter, export_interval_millis=HEALTH_INTERVAL_MS
            )
            _use_health(source, reader)
    return True


def _clean(attributes: Mapping[str, Scalar | None]) -> dict[str, Scalar]:
    cleaned = {k: v for k, v in attributes.items() if k in ALLOWED_ATTRIBUTES and v is not None}
    cleaned.pop("tenant", None)  # only the hash below may use this name
    tenant_id = attributes.get("tenant_id")
    if tenant_id is not None:
        cleaned["tenant"] = hash_tenant_id(str(tenant_id))
    return cleaned


def set_attributes(target: Span, attributes: Mapping[str, Scalar | None]) -> None:
    """Set the allowed *attributes* on *target*; drop every other key."""
    target.set_attributes(_clean(attributes))


def record_error(target: Span, error: str) -> None:
    """Mark *target* as failed with the class name *error*."""
    target.set_attribute("error.type", error)
    target.set_status(Status(StatusCode.ERROR))


def start_span(name: str, attributes: Mapping[str, Scalar | None]) -> Span:
    """Start a span that the caller ends (Celery signals have no ``with`` block)."""
    return _tracer.start_span(name, attributes=_clean(attributes))


@contextmanager
def span(name: str, attributes: Mapping[str, Scalar | None] | None = None) -> Generator[Span]:
    """Run the block inside a span; an exception marks it as failed and goes on."""
    with _tracer.start_as_current_span(
        name,
        attributes=_clean(attributes or {}),
        record_exception=False,  # an exception event holds the message
        set_status_on_exception=False,
    ) as current:
        try:
            yield current
        except Exception as exc:
            record_error(current, type(exc).__qualname__)
            raise


def shutdown_telemetry() -> None:
    """Send what is queued and stop the export of this process.

    A forked child only forgets the health export: it belongs to the parent process.
    """
    global _tracer, _tracer_provider, _meter_provider
    with _lock:
        health = _meter_provider if _health_pid == os.getpid() else None
        providers = (_tracer_provider, health)
        _tracer, _tracer_provider, _meter_provider = NoOpTracer(), None, None
    for provider in providers:
        if provider is None:
            continue
        try:
            provider.shutdown()
        except Exception as exc:
            _log.warning("telemetry shutdown failed: %s", type(exc).__name__)
