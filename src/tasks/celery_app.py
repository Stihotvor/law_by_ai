import logging
from collections.abc import Mapping
from typing import Any

from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging, task_postrun, task_prerun

from config.settings import get_settings
from core.observability.logging_setup import bind_task_id, configure_logging, unbind_task_id
from core.security.tenant import get_current_tenant

settings = get_settings()

BACKFILL_VECTORS = "backfill_document_vectors"
FETCH_DOCUMENT = "fetch_document"
FETCH_WEB_PAGE = "fetch_web_page"
INDEX_DOCUMENT = "index_document"
PURGE_EXPIRED_ANSWERS = "purge_expired_answers"
PURGE_EXPIRED_FAILED_TASKS = "purge_expired_failed_tasks"
SYNC_GRAPH = "sync_graph"
REBUILD_GRAPH = "rebuild_graph"
PURGE_EXPIRED_PROGRESS = "purge_expired_progress"
REBUILD_VECTORS = "rebuild_document_vectors"
PACK_VERSIONS = "pack_document_versions"
SAVE_UPLOAD = "save_upload"
UPDATE_LAW_VERSIONS = "update_law_versions"
FETCH_ACT_TITLES = "fetch_act_titles"

app = Celery(
    "law_by_ai",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend_url,
    include=[
        "tasks.act_titles",
        "tasks.fetch",
        "tasks.purge",
        "tasks.failures",
        "tasks.graph",
        "tasks.law_versions",
        "tasks.index",
        "tasks.rebuild",
        "tasks.telemetry",
        "tasks.versions",
    ],
)

# Daily entries, the graph sync each minute and the act titles every five; the worker runs beat
# (``celery worker --beat``).
app.conf.beat_schedule = {
    "purge-expired-answers": {
        "task": PURGE_EXPIRED_ANSWERS,
        "schedule": crontab(hour=3, minute=0),
    },
    "purge-expired-failed-tasks": {
        "task": PURGE_EXPIRED_FAILED_TASKS,
        "schedule": crontab(hour=3, minute=10),
    },
    "sync-graph": {
        "task": SYNC_GRAPH,
        "schedule": crontab(),
        # A run that waited longer than this is replaced by the next one.
        "options": {"expires": 50},
    },
    "fetch-act-titles": {
        "task": FETCH_ACT_TITLES,
        "schedule": crontab(minute="*/5"),
        "options": {"expires": 240},
    },
    "purge-expired-progress": {
        "task": PURGE_EXPIRED_PROGRESS,
        "schedule": crontab(hour=3, minute=20),
    },
    "backfill-document-vectors": {
        "task": BACKFILL_VECTORS,
        "schedule": crontab(hour=3, minute=30),
    },
    "update-law-versions": {
        "task": UPDATE_LAW_VERSIONS,
        "schedule": crontab(day_of_week="sunday", hour=4, minute=0),
    },
    "pack-document-versions": {
        "task": PACK_VERSIONS,
        "schedule": crontab(hour=3, minute=40),
    },
}


@setup_logging.connect
def _setup_logging(loglevel: int = logging.INFO, **_: object) -> None:
    """Configure the logs of a worker; Celery then installs no handler of its own."""
    configure_logging(loglevel)


@task_prerun.connect
def _bind_task_id(task_id: str, **_: object) -> None:
    bind_task_id(task_id)


@task_postrun.connect
def _unbind_task_id(**_: object) -> None:
    unbind_task_id()


def request_tenant(request: Any) -> object:
    """Return the raw tenant value of a task request, else from its headers. Not validated."""
    value = request.get("tenant_id")
    if value is None:
        headers = getattr(request, "headers", None)
        if isinstance(headers, Mapping):
            value = headers.get("tenant_id")
    return value


def queue_document_index(document_id: str, tenant: str | None = None) -> None:
    """Queue ``index_document`` for one document; raise when the broker does not take it.

    *tenant* (else the current one) is the tenant whose admins see a failure of the task. It
    does not limit the task, which reads the tenant of the document itself.

    The task reads the current state of the document, so it is right after every change:
    a new text, an approval or a delete. No result is kept.
    """
    owner = tenant or get_current_tenant()
    app.send_task(
        INDEX_DOCUMENT,
        args=[document_id],
        retry=False,
        ignore_result=True,
        headers={"tenant_id": owner} if owner else None,
    )
