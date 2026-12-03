"""Celery background tasks for backfill, incremental sync, and webhook processing."""

import asyncio
from datetime import datetime, timezone
from uuid import uuid4

import structlog

from app.config import get_settings
from app.data_sync.celery_app import celery_app
from app.data_sync.normalizer import (
    update_sync_checkpoint,
    upsert_dispute_record,
    upsert_invoice_record,
    upsert_transaction_record,
)
from app.database.connection import SyncSessionLocal
from app.database.models import RawPayPalEvent, SyncJob
from app.providers.factory import get_payment_provider
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

logger = structlog.get_logger(__name__)


@celery_app.task(name="app.data_sync.tasks.ping")
def ping() -> dict[str, str]:
    """Lightweight Celery worker health check task."""
    return {"status": "pong"}


async def _fetch_paginated_resource(resource: str, max_pages: int = 5) -> list[dict]:
    """Fetch paginated items for a resource via the configured PaymentProvider."""
    settings = get_settings()
    engine = create_async_engine(settings.DATABASE_URL, poolclass=NullPool)
    session_factory = async_sessionmaker(bind=engine, class_=AsyncSession, expire_on_commit=False)
    items: list[dict] = []
    try:
        async with session_factory() as adb:
            provider = get_payment_provider(adb)
            for page in range(1, max_pages + 1):
                filters = {"page": page, "page_size": 50}
                if resource == "invoices":
                    resp = await provider.list_invoices(filters)
                elif resource == "transactions":
                    resp = await provider.list_transactions(filters)
                elif resource == "disputes":
                    resp = await provider.list_disputes(filters)
                else:
                    break

                batch = resp.get("items", [])
                items.extend(batch)
                if not resp.get("has_more"):
                    break
    finally:
        await engine.dispose()
    return items


@celery_app.task(
    bind=True,
    name="app.data_sync.tasks.run_backfill_sync",
    max_retries=3,
    default_retry_delay=5,
)
def run_backfill_sync(self, resources: list[str] | None = None, max_pages: int = 2) -> dict:
    """Run paginated backfill synchronization with checkpoints and job tracking."""
    target_resources = resources or ["invoices", "transactions", "disputes"]
    settings = get_settings()
    data_source = "SYNTHETIC" if settings.PAYPAL_ENV == "MOCK" else "PAYPAL_SANDBOX"
    summary: dict[str, int] = {}

    for resource in target_resources:
        with SyncSessionLocal() as db:
            job = SyncJob(
                id=str(uuid4()),
                resource_type=resource,
                sync_mode="backfill",
                status="RUNNING",
                attempt_count=self.request.retries + 1,
                started_at=datetime.now(timezone.utc),
            )
            db.add(job)
            db.commit()

            try:
                items = asyncio.run(_fetch_paginated_resource(resource, max_pages=max_pages))
                for item in items:
                    if resource == "invoices":
                        upsert_invoice_record(db, item, data_source=data_source)
                    elif resource == "transactions":
                        upsert_transaction_record(db, item, data_source=data_source)
                    elif resource == "disputes":
                        upsert_dispute_record(db, item, data_source=data_source)

                update_sync_checkpoint(db, resource, cursor_token=f"page:{max_pages}")
                job.status = "COMPLETED"
                job.records_processed = len(items)
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
                summary[resource] = len(items)
            except Exception as exc:
                job.status = "FAILED"
                job.error_message = str(exc)[:500]
                job.completed_at = datetime.now(timezone.utc)
                db.commit()
                logger.warning("backfill_sync_failed", resource=resource, error=str(exc))
                raise self.retry(exc=exc, countdown=2 ** self.request.retries)

    return {"status": "completed", "mode": "backfill", "processed": summary}


@celery_app.task(
    bind=True,
    name="app.data_sync.tasks.run_incremental_sync",
    max_retries=3,
    default_retry_delay=5,
)
def run_incremental_sync(self, resources: list[str] | None = None) -> dict:
    """Run scheduled incremental sync using persisted checkpoints."""
    return run_backfill_sync(resources=resources, max_pages=1)


@celery_app.task(
    bind=True,
    name="app.data_sync.tasks.process_webhook_event",
    max_retries=3,
    default_retry_delay=5,
)
def process_webhook_event(self, provider_event_id: str) -> dict:
    """Process a persisted, verified webhook event idempotently."""
    with SyncSessionLocal() as db:
        event = (
            db.query(RawPayPalEvent)
            .filter(RawPayPalEvent.provider_event_id == provider_event_id)
            .one_or_none()
        )
        if not event:
            return {"status": "not_found", "provider_event_id": provider_event_id}

        if event.processing_status == "PROCESSED":
            return {"status": "already_processed", "provider_event_id": provider_event_id}

        try:
            payload = event.raw_payload
            resource = payload.get("resource", {})
            event_type = event.event_type.upper()

            if "INVOICE" in event_type and resource.get("id"):
                upsert_invoice_record(
                    db,
                    {
                        "id": resource["id"],
                        "status": resource.get("status", "SENT"),
                        "amount": resource.get("amount", {}).get("value", "0.00"),
                        "currency": resource.get("amount", {}).get("currency_code", "USD"),
                        "customer_ref": resource.get("customer_ref", "user_123"),
                    },
                    data_source="PAYPAL_SANDBOX",
                )
            elif "DISPUTE" in event_type and resource.get("dispute_id"):
                upsert_dispute_record(
                    db,
                    {
                        "id": resource["dispute_id"],
                        "status": resource.get("status", "OPEN"),
                        "reason": resource.get("reason", "OTHER"),
                        "amount": resource.get("dispute_amount", {}).get("value", "0.00"),
                        "currency": resource.get("dispute_amount", {}).get("currency_code", "USD"),
                        "customer_ref": resource.get("customer_ref", "user_123"),
                    },
                    data_source="PAYPAL_SANDBOX",
                )

            event.processing_status = "PROCESSED"
            event.processed_at = datetime.now(timezone.utc)
            db.commit()
            return {"status": "processed", "provider_event_id": provider_event_id}
        except Exception as exc:
            event.processing_status = "FAILED"
            event.error_message = str(exc)[:500]
            db.commit()
            raise self.retry(exc=exc, countdown=2 ** self.request.retries)
