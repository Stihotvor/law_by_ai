# Observability

Structured, anonymized telemetry (ADR-0005).

- `logging_setup.py` — `configure_logging()`: JSON logs of the app and the worker, without personal data or secrets
- OpenTelemetry metrics and traces: not built yet

Modules keep `_log = logging.getLogger(__name__)`. Never put a question, a document text or a
personal value in the message itself: the formatter removes emails, tenant ids and secrets,
and it cannot recognise free text.

Planned export path: OTel → Grafana Alloy → Grafana Cloud.
