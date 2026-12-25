# Decision: traces and health metrics to a local Grafana Alloy

## Problem
Nobody could see how long a search or a task takes, or whether a service was down an hour ago.

## Decision
- The app and the worker send OTLP over HTTP to a local `alloy` service. Alloy writes what it receives to its own log. There is no remote exporter, so nothing leaves the host.
- `OTEL_EXPORTER_OTLP_ENDPOINT` is the switch. Empty means off, and every telemetry call then does nothing.
- An allowlist of attribute names, not a blocklist: a new attribute stays inside the process until someone adds it to `ALLOWED_ATTRIBUTES`.
- Nothing depends on `alloy`. Without it the app and the worker run and drop their telemetry.

## Contract (checked against the code)

| Call | Effect |
|---|---|
| `configure_telemetry()` | Starts the trace export of this process once. False when the endpoint is empty. |
| `start_health_metrics(source)` | Exports the gauge `service.health` every 30 s, one point per service. |
| `span(name, attributes)` | Drops keys outside the allowlist, replaces `tenant_id` by its 12-character hash. An exception sets `error.type` to the class name and is raised again. |
| `shutdown_telemetry()` | Sends what is queued and stops. |

| Signal | From | Attributes |
|---|---|---|
| Span `search` | `HybridSearch.search` | tenant hash, number of hits, sources that are down |
| Span `task.run` | each worker child | task name, state, tenant hash, error class |
| Gauge `service.health` | the parent process of the worker | service name |

Services in the gauge: `postgres`, `redis`, `qdrant`, `memgraph` (from `core.health`), `s3`, `app`, `celery-worker`. The value of `celery-worker` is always 1: when the worker is down, its points stop. `alloy` does not report itself.

## Why the parent process of the worker exports the health
It always runs and there is one of it. The app has no code running before the first visit. A Celery task would need the broker to report that the broker is down.

The OpenTelemetry SDK starts the export thread again in each forked child. Celery forks a new child when one dies, so the callback of the gauge returns nothing outside the process that started it, and a child never shuts that export down.

## Limits
- Telemetry adds 45 to 75 MiB to the worker. Two documents of 5,000,000 characters at once needed 826 MiB before this change and 891 MiB with it, above the limit of 640 MiB. The owner chose on 2026-12-25 to restart a child that grew large and to raise the limit to 896 MiB. The restart size is 350000 KiB, because the first idea of 200000 restarted a child after each small task. The peak is 798 MiB now. `docs/operations.md` has the numbers.
- The container log of `alloy` rotates at 3 files of 10 MB.
- The address is not checked: a value outside the host sends the data there. An internal service can also write to Alloy without a password. `docs/operations.md` tells the operator both.
- The debug exporter of Alloy is an experimental component, so `--stability.level=experimental` is set.
- A trace does not go from the app to the worker yet.
- The search span measures the time of a search, also in the assistant. There is no separate latency metric.

## Assumed owner decisions
- ADR-0005 becomes `accepted` with the merge of this change.
- `docker/.env.example` turns the export on, because it stays on the host. An existing `docker/.env` keeps its value.
