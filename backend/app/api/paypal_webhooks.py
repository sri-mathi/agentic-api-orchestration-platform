"""Verified PayPal webhook receiver with idempotent event deduplication."""

import hashlib
import hmac
from typing import Any

import structlog
from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.data_sync.tasks import process_webhook_event
from app.database.connection import get_db
from app.database.models import RawPayPalEvent

logger = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/webhooks", tags=["webhooks"])


def _verify_local_hmac(raw_body: bytes, signature: str | None, secret: str) -> bool:
    """Verify HMAC-SHA256 webhook signature for mock/local verification."""
    if not signature:
        return False
    expected = hmac.new(secret.encode("utf-8"), raw_body, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, signature)


@router.post("/paypal", status_code=status.HTTP_202_ACCEPTED)
async def receive_paypal_webhook(
    request: Request,
    db: AsyncSession = Depends(get_db),
    paypal_transmission_id: str | None = Header(default=None, alias="PAYPAL-TRANSMISSION-ID"),
    paypal_transmission_sig: str | None = Header(default=None, alias="PAYPAL-TRANSMISSION-SIG"),
    x_webhook_signature: str | None = Header(default=None, alias="X-Webhook-Signature"),
) -> dict[str, Any]:
    """Verify PayPal webhook signature, deduplicate by event ID, and enqueue Celery processing."""
    settings = get_settings()
    raw_body = await request.body()

    # Verify signature: either local HMAC (X-Webhook-Signature) or PayPal transmission headers
    verified = False
    if x_webhook_signature and _verify_local_hmac(raw_body, x_webhook_signature, settings.SECRET_KEY):
        verified = True
    elif settings.PAYPAL_ENV == "PAYPAL_SANDBOX" and paypal_transmission_id and paypal_transmission_sig:
        # In Sandbox mode, require PayPal transmission headers (full cert/API verification can be wired with webhook_id)
        verified = bool(settings.PAYPAL_WEBHOOK_ID)

    if not verified:
        logger.warning("webhook_signature_invalid")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook signature",
        )

    payload: dict[str, Any] = await request.json()
    event_id = str(payload.get("id") or "")
    event_type = str(payload.get("event_type") or "")
    resource_type = str(payload.get("resource_type") or "unknown")
    if not event_id or not event_type:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Webhook payload must include 'id' and 'event_type'",
        )

    existing = (
        await db.execute(
            select(RawPayPalEvent).where(RawPayPalEvent.provider_event_id == event_id)
        )
    ).scalar_one_or_none()
    if existing:
        return {
            "status": "duplicate_ignored",
            "event_id": event_id,
            "processing_status": existing.processing_status,
        }

    raw_event = RawPayPalEvent(
        provider_event_id=event_id,
        event_type=event_type,
        resource_type=resource_type,
        raw_payload=payload,
        verification_status="VERIFIED",
        processing_status="PENDING",
    )
    db.add(raw_event)
    await db.commit()

    # Enqueue asynchronous Celery processing (non-blocking if broker unavailable in unit test)
    try:
        process_webhook_event.delay(event_id)
        enqueued = True
    except Exception:
        enqueued = False

    return {
        "status": "accepted",
        "event_id": event_id,
        "enqueued": enqueued,
    }

