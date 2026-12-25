# Tasks

Celery task layer for long-running work (ADR-0006). Broker and result backend:
Redis (MVP); PostgreSQL result backend in production.

- `celery_app.py` — Celery application (broker/backend from `config.settings`)
- `etl_tasks.py` — wrappers around agent methods (fetch, process, ...)
- `graph.py` — `sync_graph` (each minute: queued documents to the graph) and
  `rebuild_graph` (queue every law again)
- `failed_tasks.py` — in-DB failure registry + re-run
