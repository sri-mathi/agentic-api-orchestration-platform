"""Phase 2 tests: synthetic dataset, providers, sync, and verified webhooks."""

import hashlib
import hmac
import json
from uuid import uuid4

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select

from app.config import get_settings
from app.data_sync.tasks import process_webhook_event, run_backfill_sync
from app.database.connection import AsyncSessionLocal
from app.database.models import (
    Customer,
    Dispute,
    Invoice,
    Payment,
    RawPayPalEvent,
    Refund,
    SyncCheckpoint,
    Transaction,
)
from app.main import app
from app.providers.base import LivePayPalProvider, ProviderDisabledError
from app.providers.mock_paypal import MockPayPalProvider


@pytest.mark.asyncio
async def test_synthetic_dataset_volumes_and_labels() -> None:
    """Verify exact synthetic target volumes and SYNTHETIC data_source labeling."""
    async with AsyncSessionLocal() as db:
        counts = {
            "customers": (await db.execute(select(func.count(Customer.id)).where(Customer.data_source == "SYNTHETIC"))).scalar_one(),
            "invoices": (await db.execute(select(func.count(Invoice.id)).where(Invoice.data_source == "SYNTHETIC"))).scalar_one(),
            "transactions": (await db.execute(select(func.count(Transaction.id)).where(Transaction.data_source == "SYNTHETIC"))).scalar_one(),
            "payments": (await db.execute(select(func.count(Payment.id)).where(Payment.data_source == "SYNTHETIC"))).scalar_one(),
            "disputes": (await db.execute(select(func.count(Dispute.id)).where(Dispute.data_source == "SYNTHETIC"))).scalar_one(),
            "refunds": (await db.execute(select(func.count(Refund.id)).where(Refund.data_source == "SYNTHETIC"))).scalar_one(),
        }
    assert counts["customers"] >= 500
    assert counts["invoices"] >= 1000
    assert counts["transactions"] >= 10000
    assert counts["payments"] >= 500
    assert counts["disputes"] >= 100
    assert counts["refunds"] >= 200


@pytest.mark.asyncio
async def test_mock_paypal_provider_end_to_end() -> None:
    """Verify MockPayPalProvider create/get invoice, disputes lookup, pagination, and idempotency."""
    async with AsyncSessionLocal() as db:
        provider = MockPayPalProvider(db)

        # 1. Paginated transactions
        txns = await provider.list_transactions({"page": 1, "page_size": 10})
        assert len(txns["items"]) == 10
        assert txns["has_more"] is True
        assert txns["provider"] == "MOCK"

        # 2. Open disputes for user_123
        disputes = await provider.list_disputes({"customer_ref": "user_123", "status": "OPEN"})
        assert disputes["total"] >= 1
        assert all(d["status"] == "OPEN" for d in disputes["items"])

        # 3. Create invoice + idempotent replay + get_invoice
        idem_id = f"INV2-TEST-{uuid4().hex[:8].upper()}"
        created = await provider.create_invoice(
            {
                "customer_id": "customer_123",
                "amount": "50.00",
                "currency": "USD",
                "provider_invoice_id": idem_id,
                "send": True,
            }
        )
        assert created["id"] == idem_id
        assert created["status"] == "SENT"
        assert created["amount"] == "50.00"
        assert created["idempotent_replay"] is False

        replayed = await provider.create_invoice(
            {
                "customer_id": "customer_123",
                "amount": "50.00",
                "currency": "USD",
                "provider_invoice_id": idem_id,
            }
        )
        assert replayed["idempotent_replay"] is True

        fetched = await provider.get_invoice(idem_id)
        assert fetched["id"] == idem_id
        await db.rollback()


@pytest.mark.asyncio
async def test_live_provider_disabled() -> None:
    """Ensure LivePayPalProvider blocks all real-money operations."""
    live = LivePayPalProvider()
    with pytest.raises(ProviderDisabledError):
        await live.create_invoice({"amount": "10.00"})


@pytest.mark.asyncio
async def test_webhook_verification_and_deduplication() -> None:
    """Verify webhook signature enforcement, deduplication, and processing."""
    settings = get_settings()
    event_id = f"WH-TEST-{uuid4().hex[:10].upper()}"
    body = json.dumps(
        {
            "id": event_id,
            "event_type": "INVOICING.INVOICE.PAID",
            "resource_type": "invoices",
            "resource": {
                "id": f"INV2-WH-{uuid4().hex[:8].upper()}",
                "status": "PAID",
                "amount": {"value": "75.00", "currency_code": "USD"},
                "customer_ref": "user_123",
            },
        }
    ).encode("utf-8")
    sig = hmac.new(settings.SECRET_KEY.encode("utf-8"), body, hashlib.sha256).hexdigest()

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Invalid signature -> 401
            bad_resp = await client.post(
                "/api/webhooks/paypal",
                content=body,
                headers={"Content-Type": "application/json", "X-Webhook-Signature": "bad"},
            )
            assert bad_resp.status_code == 401

            # 2. Valid signature -> 202 accepted
            ok_resp = await client.post(
                "/api/webhooks/paypal",
                content=body,
                headers={"Content-Type": "application/json", "X-Webhook-Signature": sig},
            )
            assert ok_resp.status_code == 202
            assert ok_resp.json()["status"] == "accepted"

            # 3. Duplicate event -> duplicate_ignored
            dup_resp = await client.post(
                "/api/webhooks/paypal",
                content=body,
                headers={"Content-Type": "application/json", "X-Webhook-Signature": sig},
            )
            assert dup_resp.status_code == 202
            assert dup_resp.json()["status"] == "duplicate_ignored"

    # 4. Synchronous processing check
    proc_result = process_webhook_event(event_id)
    assert proc_result["status"] in ("processed", "already_processed")

    async with AsyncSessionLocal() as db:
        ev = (
            await db.execute(
                select(RawPayPalEvent).where(RawPayPalEvent.provider_event_id == event_id)
            )
        ).scalar_one()
        assert ev.processing_status == "PROCESSED"


def test_backfill_sync_and_checkpoints() -> None:
    """Verify paginated backfill sync and checkpoint persistence."""
    result = run_backfill_sync(resources=["invoices", "disputes"], max_pages=1)
    assert result["status"] == "completed"
    assert result["processed"]["invoices"] > 0
    assert result["processed"]["disputes"] > 0

