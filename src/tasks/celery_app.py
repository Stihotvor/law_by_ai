from celery import Celery
from celery.schedules import crontab

from config.settings import get_settings

settings = get_settings()

FETCH_DOCUMENT = "fetch_document"
PURGE_EXPIRED_ANSWERS = "purge_expired_answers"

app = Celery(
    "law_by_ai",
    broker=settings.celery_broker_url,
    backend=settings.celery_result_backend_url,
    include=["tasks.fetch", "tasks.purge"],
)

# One daily entry; the worker runs beat (``celery worker --beat``).
app.conf.beat_schedule = {
    "purge-expired-answers": {
        "task": PURGE_EXPIRED_ANSWERS,
        "schedule": crontab(hour=3, minute=0),
    },
}
