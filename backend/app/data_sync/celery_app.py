"""Celery application configuration for background sync and ingestion."""

from celery import Celery
from celery.schedules import crontab

from app.config import get_settings

settings = get_settings()

celery_app = Celery(
    "datazoic_worker",
    broker=settings.CELERY_BROKER_URL,
    backend=settings.CELERY_RESULT_BACKEND,
    include=[
        "app.data_sync.tasks",
    ],
)

celery_app.conf.update(
    task_serializer="json",
    accept_content=["json"],
    result_serializer="json",
    timezone="UTC",
    enable_utc=True,
    task_track_started=True,
    task_acks_late=True,
    worker_prefetch_multiplier=1,
    task_default_retry_delay=10,
    task_max_retries=3,
    beat_schedule={
        "incremental-paypal-sync-every-15m": {
            "task": "app.data_sync.tasks.run_incremental_sync",
            "schedule": crontab(minute="*/15"),
            "args": (["invoices", "transactions", "disputes"],),
        },
    },
)

