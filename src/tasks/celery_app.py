from celery import Celery
from celery.schedules import crontab

from config.settings import get_settings

settings = get_settings()

FETCH_DOCUMENT = "fetch_document"
PURGE_EXPIRED_ANSWERS = "purge_expired_answers"
PURGE_EXPIRED_FAILED_TASKS = "purge_expired_failed_tasks"
SYNC_GRAPH = "sync_graph"
REBUILD_GRAPH = "rebuild_graph"
PURGE_EXPIRED_PROGRESS = "purge_expired_progress"

app = Celery(
    "law_by_ai",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend_url,
    include=["tasks.fetch", "tasks.purge", "tasks.failures", "tasks.graph"],
)

# Three daily purges, and the graph sync each minute; the worker runs beat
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
    "purge-expired-progress": {
        "task": PURGE_EXPIRED_PROGRESS,
        "schedule": crontab(hour=3, minute=20),
    },
}
