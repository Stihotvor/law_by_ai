import logging

from celery import Celery
from celery.schedules import crontab
from celery.signals import setup_logging, task_postrun, task_prerun

from config.settings import get_settings
from core.observability.logging_setup import bind_task_id, configure_logging, unbind_task_id

settings = get_settings()

FETCH_DOCUMENT = "fetch_document"
PURGE_EXPIRED_ANSWERS = "purge_expired_answers"
PURGE_EXPIRED_FAILED_TASKS = "purge_expired_failed_tasks"

app = Celery(
    "law_by_ai",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend_url,
    include=["tasks.fetch", "tasks.purge", "tasks.failures"],
)

# Two daily entries; the worker runs beat (``celery worker --beat``).
app.conf.beat_schedule = {
    "purge-expired-answers": {
        "task": PURGE_EXPIRED_ANSWERS,
        "schedule": crontab(hour=3, minute=0),
    },
    "purge-expired-failed-tasks": {
        "task": PURGE_EXPIRED_FAILED_TASKS,
        "schedule": crontab(hour=3, minute=10),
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
