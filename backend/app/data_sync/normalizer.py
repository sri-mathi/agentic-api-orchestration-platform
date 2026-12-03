"""Idempotent normalization and PostgreSQL upserts for PayPal/Mock records."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.database.models import (
    Customer,
    Dispute,
    Invoice,
    SyncCheckpoint,
    Transaction,
)


def _get_or_create_default_customer(db: Session, external_ref: str, data_source: str) -> str:
    """Resolve an existing customer by external_ref or create a placeholder mapping."""
    existing = db.execute(
        select(Customer).where(Customer.external_ref == external_ref)
    ).scalar_one_or_none()
    if existing:
        return existing.id

    customer = Customer(
        id=str(uuid4()),
        external_ref=external_ref,
        provider_customer_id=f"PP-{external_ref}",
        name=f"Synced Customer ({external_ref})",
        email=f"{external_ref}@synced.example.com",
        country="US",
        data_source=data_source,
    )
    db.add(customer)
    db.flush()
    return customer.id


def upsert_invoice_record(
    db: Session, payload: dict[str, Any], data_source: str = "PAYPAL_SANDBOX"
) -> str:
    """Idempotently upsert an invoice by provider_invoice_id."""
    provider_id = str(payload["id"])
    customer_id = payload.get("customer_id")
    if not customer_id:
        customer_ref = str(payload.get("customer_ref", "user_123"))
        customer_id = _get_or_create_default_customer(db, customer_ref, data_source)

    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(Invoice)
        .values(
            id=str(uuid4()),
            provider_invoice_id=provider_id,
            customer_id=customer_id,
            invoice_number=str(payload.get("invoice_number", provider_id)),
            amount=Decimal(str(payload.get("amount", "0.00"))),
            currency=str(payload.get("currency", "USD")).upper()[:3],
            status=str(payload.get("status", "DRAFT")).upper(),
            issued_at=now,
            data_source=data_source,
            raw_payload=payload,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["provider_invoice_id"],
            set_={
                "status": str(payload.get("status", "DRAFT")).upper(),
                "amount": Decimal(str(payload.get("amount", "0.00"))),
                "raw_payload": payload,
                "updated_at": now,
            },
        )
    )
    db.execute(stmt)
    return provider_id


def upsert_transaction_record(
    db: Session, payload: dict[str, Any], data_source: str = "PAYPAL_SANDBOX"
) -> str:
    """Idempotently upsert a transaction by provider_transaction_id."""
    provider_id = str(payload["id"])
    customer_id = payload.get("customer_id")
    if not customer_id:
        customer_ref = str(payload.get("customer_ref", "user_123"))
        customer_id = _get_or_create_default_customer(db, customer_ref, data_source)

    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(Transaction)
        .values(
            id=str(uuid4()),
            provider_transaction_id=provider_id,
            customer_id=customer_id,
            amount=Decimal(str(payload.get("amount", "0.00"))),
            currency=str(payload.get("currency", "USD")).upper()[:3],
            status=str(payload.get("status", "COMPLETED")).upper(),
            transaction_type=str(payload.get("transaction_type", "PAYPAL_PAYMENT")),
            occurred_at=now,
            data_source=data_source,
            raw_payload=payload,
            created_at=now,
        )
        .on_conflict_do_update(
            index_elements=["provider_transaction_id"],
            set_={
                "status": str(payload.get("status", "COMPLETED")).upper(),
                "raw_payload": payload,
            },
        )
    )
    db.execute(stmt)
    return provider_id


def upsert_dispute_record(
    db: Session, payload: dict[str, Any], data_source: str = "PAYPAL_SANDBOX"
) -> str:
    """Idempotently upsert a dispute by provider_dispute_id."""
    provider_id = str(payload["id"])
    customer_id = payload.get("customer_id")
    if not customer_id:
        customer_ref = str(payload.get("customer_ref", "user_123"))
        customer_id = _get_or_create_default_customer(db, customer_ref, data_source)

    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(Dispute)
        .values(
            id=str(uuid4()),
            provider_dispute_id=provider_id,
            customer_id=customer_id,
            reason=str(payload.get("reason", "OTHER")),
            status=str(payload.get("status", "OPEN")).upper(),
            amount=Decimal(str(payload.get("amount", "0.00"))),
            currency=str(payload.get("currency", "USD")).upper()[:3],
            data_source=data_source,
            opened_at=now,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["provider_dispute_id"],
            set_={
                "status": str(payload.get("status", "OPEN")).upper(),
                "updated_at": now,
            },
        )
    )
    db.execute(stmt)
    return provider_id


def update_sync_checkpoint(
    db: Session, resource_type: str, cursor_token: str | None = None
) -> None:
    """Persist sync checkpoint cursor and last_synced_at timestamp."""
    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(SyncCheckpoint)
        .values(
            id=str(uuid4()),
            resource_type=resource_type,
            cursor_token=cursor_token,
            last_synced_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["resource_type"],
            set_={
                "cursor_token": cursor_token,
                "last_synced_at": now,
                "updated_at": now,
            },
        )
    )
    db.execute(stmt)

