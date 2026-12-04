"""FastAPI router for PayPal Data Explorer and deterministic SQL Financial Analytics."""

from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_db
from app.database.models import (
    Customer,
    Dispute,
    Invoice,
    Refund,
    Transaction,
)

router = APIRouter(tags=["paypal-data-analytics"])


@router.get("/api/analytics/sales-summary")
async def get_sales_summary(
    days: int = Query(default=30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Deterministic parameterized SQL analytics for completed sales grouped by currency."""
    now = datetime.now(timezone.utc)
    start_dt = now - timedelta(days=days)
    stmt = (
        select(
            Transaction.currency,
            func.sum(Transaction.amount).label("total_sales"),
            func.count(Transaction.id).label("transaction_count"),
        )
        .where(
            Transaction.status == "COMPLETED",
            Transaction.occurred_at >= start_dt,
            Transaction.occurred_at <= now,
        )
        .group_by(Transaction.currency)
    )
    rows = (await db.execute(stmt)).all()
    return {
        "metric": "completed_gross_sales_before_refunds",
        "window_days": days,
        "totals_by_currency": [
            {
                "currency": r.currency,
                "total_sales": str(r.total_sales),
                "transaction_count": r.transaction_count,
            }
            for r in rows
        ],
    }


@router.get("/api/paypal-data/customers")
async def list_customers(
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    offset = (page - 1) * page_size
    stmt = select(Customer)
    count_stmt = select(func.count(Customer.id))
    if search:
        pat = f"%{search}%"
        cond = Customer.external_ref.ilike(pat) | Customer.name.ilike(pat) | Customer.email.ilike(pat)
        stmt = stmt.where(cond)
        count_stmt = count_stmt.where(cond)

    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(stmt.order_by(Customer.created_at.desc()).offset(offset).limit(page_size))
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "external_ref": r.external_ref,
                "provider_customer_id": r.provider_customer_id,
                "name": r.name,
                "email": r.email,
                "country": r.country,
                "data_source": r.data_source,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/api/paypal-data/invoices")
async def list_invoices(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    offset = (page - 1) * page_size
    stmt = select(Invoice)
    count_stmt = select(func.count(Invoice.id))
    if status:
        stmt = stmt.where(Invoice.status == status.upper())
        count_stmt = count_stmt.where(Invoice.status == status.upper())
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(stmt.order_by(Invoice.issued_at.desc()).offset(offset).limit(page_size))
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "provider_invoice_id": r.provider_invoice_id,
                "invoice_number": r.invoice_number,
                "amount": str(r.amount),
                "currency": r.currency,
                "status": r.status,
                "issued_at": r.issued_at.isoformat(),
                "data_source": r.data_source,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/api/paypal-data/transactions")
async def list_transactions(
    status: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    offset = (page - 1) * page_size
    stmt = select(Transaction)
    count_stmt = select(func.count(Transaction.id))
    if status:
        stmt = stmt.where(Transaction.status == status.upper())
        count_stmt = count_stmt.where(Transaction.status == status.upper())
    if currency:
        stmt = stmt.where(Transaction.currency == currency.upper())
        count_stmt = count_stmt.where(Transaction.currency == currency.upper())
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(stmt.order_by(Transaction.occurred_at.desc()).offset(offset).limit(page_size))
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "provider_transaction_id": r.provider_transaction_id,
                "amount": str(r.amount),
                "currency": r.currency,
                "status": r.status,
                "transaction_type": r.transaction_type,
                "occurred_at": r.occurred_at.isoformat(),
                "data_source": r.data_source,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/api/paypal-data/disputes")
async def list_disputes(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    offset = (page - 1) * page_size
    stmt = select(Dispute)
    count_stmt = select(func.count(Dispute.id))
    if status:
        stmt = stmt.where(Dispute.status == status.upper())
        count_stmt = count_stmt.where(Dispute.status == status.upper())
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(stmt.order_by(Dispute.opened_at.desc()).offset(offset).limit(page_size))
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "provider_dispute_id": r.provider_dispute_id,
                "reason": r.reason,
                "status": r.status,
                "amount": str(r.amount),
                "currency": r.currency,
                "opened_at": r.opened_at.isoformat(),
                "data_source": r.data_source,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }


@router.get("/api/paypal-data/refunds")
async def list_refunds(
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    offset = (page - 1) * page_size
    stmt = select(Refund)
    count_stmt = select(func.count(Refund.id))
    if status:
        stmt = stmt.where(Refund.status == status.upper())
        count_stmt = count_stmt.where(Refund.status == status.upper())
    total = (await db.execute(count_stmt)).scalar_one()
    rows = (
        await db.execute(stmt.order_by(Refund.created_at.desc()).offset(offset).limit(page_size))
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "provider_refund_id": r.provider_refund_id,
                "amount": str(r.amount),
                "currency": r.currency,
                "status": r.status,
                "reason": r.reason,
                "created_at": r.created_at.isoformat(),
                "data_source": r.data_source,
            }
            for r in rows
        ],
        "total": total,
        "page": page,
        "page_size": page_size,
    }

