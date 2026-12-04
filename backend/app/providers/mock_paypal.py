"""PostgreSQL-backed MockPayPalProvider using synthetic/synced records."""

from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Customer, Dispute, Invoice, Payment, Refund, Transaction
from app.providers.base import PaymentProvider, ProviderError


def _is_valid_uuid(value: str) -> bool:
    try:
        UUID(value)
        return True
    except (ValueError, TypeError):
        return False


class MockPayPalProvider(PaymentProvider):
    """Simulates PayPal REST operations against normalized PostgreSQL records."""

    provider_name = "MOCK"

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def _resolve_customer(self, customer_ref: str) -> Customer | None:
        conditions = [
            Customer.external_ref == customer_ref,
            Customer.provider_customer_id == customer_ref,
        ]
        if _is_valid_uuid(customer_ref):
            conditions.append(Customer.id == customer_ref)
        stmt = select(Customer).where(or_(*conditions))
        result = await self.db.execute(stmt)
        return result.scalar_one_or_none()

    async def list_transactions(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        page = max(1, int(filters.get("page", 1)))
        page_size = min(100, max(1, int(filters.get("page_size", 20))))
        offset = (page - 1) * page_size

        stmt = select(Transaction)
        count_stmt = select(func.count(Transaction.id))

        if filters.get("customer_ref"):
            customer = await self._resolve_customer(str(filters["customer_ref"]))
            if not customer:
                return {"items": [], "total": 0, "page": page, "page_size": page_size, "data_source": "SYNTHETIC"}
            stmt = stmt.where(Transaction.customer_id == customer.id)
            count_stmt = count_stmt.where(Transaction.customer_id == customer.id)

        if filters.get("status"):
            stmt = stmt.where(Transaction.status == str(filters["status"]).upper())
            count_stmt = count_stmt.where(Transaction.status == str(filters["status"]).upper())

        total = (await self.db.execute(count_stmt)).scalar_one()
        rows = (
            await self.db.execute(
                stmt.order_by(Transaction.occurred_at.desc()).offset(offset).limit(page_size)
            )
        ).scalars().all()

        return {
            "items": [
                {
                    "id": r.provider_transaction_id,
                    "internal_id": r.id,
                    "customer_id": r.customer_id,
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
            "has_more": (offset + len(rows)) < total,
            "provider": self.provider_name,
        }

    async def list_invoices(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        page = max(1, int(filters.get("page", 1)))
        page_size = min(100, max(1, int(filters.get("page_size", 20))))
        offset = (page - 1) * page_size

        stmt = select(Invoice)
        count_stmt = select(func.count(Invoice.id))

        if filters.get("customer_ref"):
            customer = await self._resolve_customer(str(filters["customer_ref"]))
            if not customer:
                return {"items": [], "total": 0, "page": page, "page_size": page_size, "provider": self.provider_name}
            stmt = stmt.where(Invoice.customer_id == customer.id)
            count_stmt = count_stmt.where(Invoice.customer_id == customer.id)

        if filters.get("status"):
            stmt = stmt.where(Invoice.status == str(filters["status"]).upper())
            count_stmt = count_stmt.where(Invoice.status == str(filters["status"]).upper())

        total = (await self.db.execute(count_stmt)).scalar_one()
        rows = (
            await self.db.execute(
                stmt.order_by(Invoice.issued_at.desc()).offset(offset).limit(page_size)
            )
        ).scalars().all()

        return {
            "items": [
                {
                    "id": r.provider_invoice_id,
                    "internal_id": r.id,
                    "invoice_number": r.invoice_number,
                    "customer_id": r.customer_id,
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
            "has_more": (offset + len(rows)) < total,
            "provider": self.provider_name,
        }

    async def create_invoice(self, payload: dict[str, Any]) -> dict[str, Any]:
        customer_ref = str(payload.get("customer_id") or payload.get("customer_ref") or "")
        customer = await self._resolve_customer(customer_ref)
        if not customer:
            raise ProviderError(
                f"Customer '{customer_ref}' not found",
                code="CUSTOMER_NOT_FOUND",
                status_code=404,
            )

        amount = Decimal(str(payload["amount"])).quantize(Decimal("0.01"))
        if amount <= 0:
            raise ProviderError("Invoice amount must be positive", code="INVALID_AMOUNT", status_code=400)

        currency = str(payload.get("currency", "USD")).upper()
        send_immediately = bool(payload.get("send", True))
        status = "SENT" if send_immediately else "DRAFT"
        provider_invoice_id = payload.get("provider_invoice_id") or f"INV2-MOCK-{uuid4().hex[:12].upper()}"
        invoice_number = f"INV-{uuid4().hex[:8].upper()}"

        # Idempotent check by provider_invoice_id
        existing = (
            await self.db.execute(
                select(Invoice).where(Invoice.provider_invoice_id == provider_invoice_id)
            )
        ).scalar_one_or_none()
        if existing:
            return {
                "id": existing.provider_invoice_id,
                "internal_id": existing.id,
                "invoice_number": existing.invoice_number,
                "customer_ref": customer.external_ref,
                "amount": str(existing.amount),
                "currency": existing.currency,
                "status": existing.status,
                "data_source": existing.data_source,
                "provider": self.provider_name,
                "idempotent_replay": True,
            }

        invoice = Invoice(
            provider_invoice_id=provider_invoice_id,
            customer_id=customer.id,
            invoice_number=invoice_number,
            amount=amount,
            currency=currency,
            status=status,
            issued_at=datetime.now(timezone.utc),
            data_source="SYNTHETIC",
            raw_payload={"mock": True, "note": payload.get("note", "")},
        )
        self.db.add(invoice)
        await self.db.flush()

        return {
            "id": invoice.provider_invoice_id,
            "internal_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "customer_ref": customer.external_ref,
            "amount": str(invoice.amount),
            "currency": invoice.currency,
            "status": invoice.status,
            "data_source": invoice.data_source,
            "provider": self.provider_name,
            "idempotent_replay": False,
        }

    async def get_invoice(self, invoice_id: str) -> dict[str, Any]:
        conditions = [Invoice.provider_invoice_id == invoice_id]
        if _is_valid_uuid(invoice_id):
            conditions.append(Invoice.id == invoice_id)
        stmt = select(Invoice).where(or_(*conditions))
        invoice = (await self.db.execute(stmt)).scalar_one_or_none()
        if not invoice:
            raise ProviderError(
                f"Invoice '{invoice_id}' not found", code="INVOICE_NOT_FOUND", status_code=404
            )
        return {
            "id": invoice.provider_invoice_id,
            "internal_id": invoice.id,
            "invoice_number": invoice.invoice_number,
            "customer_id": invoice.customer_id,
            "amount": str(invoice.amount),
            "currency": invoice.currency,
            "status": invoice.status,
            "issued_at": invoice.issued_at.isoformat(),
            "data_source": invoice.data_source,
            "provider": self.provider_name,
        }

    async def list_disputes(self, filters: dict[str, Any] | None = None) -> dict[str, Any]:
        filters = filters or {}
        page = max(1, int(filters.get("page", 1)))
        page_size = min(100, max(1, int(filters.get("page_size", 20))))
        offset = (page - 1) * page_size

        stmt = select(Dispute)
        count_stmt = select(func.count(Dispute.id))

        if filters.get("customer_ref"):
            customer = await self._resolve_customer(str(filters["customer_ref"]))
            if not customer:
                return {"items": [], "total": 0, "page": page, "page_size": page_size, "provider": self.provider_name}
            stmt = stmt.where(Dispute.customer_id == customer.id)
            count_stmt = count_stmt.where(Dispute.customer_id == customer.id)

        if filters.get("status"):
            stmt = stmt.where(Dispute.status == str(filters["status"]).upper())
            count_stmt = count_stmt.where(Dispute.status == str(filters["status"]).upper())

        total = (await self.db.execute(count_stmt)).scalar_one()
        rows = (
            await self.db.execute(
                stmt.order_by(Dispute.opened_at.desc()).offset(offset).limit(page_size)
            )
        ).scalars().all()

        return {
            "items": [
                {
                    "id": r.provider_dispute_id,
                    "internal_id": r.id,
                    "customer_id": r.customer_id,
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
            "has_more": (offset + len(rows)) < total,
            "provider": self.provider_name,
        }

    async def get_dispute(self, dispute_id: str) -> dict[str, Any]:
        conditions = [Dispute.provider_dispute_id == dispute_id]
        if _is_valid_uuid(dispute_id):
            conditions.append(Dispute.id == dispute_id)
        stmt = select(Dispute).where(or_(*conditions))
        dispute = (await self.db.execute(stmt)).scalar_one_or_none()
        if not dispute:
            raise ProviderError(
                f"Dispute '{dispute_id}' not found", code="DISPUTE_NOT_FOUND", status_code=404
            )
        return {
            "id": dispute.provider_dispute_id,
            "internal_id": dispute.id,
            "customer_id": dispute.customer_id,
            "reason": dispute.reason,
            "status": dispute.status,
            "amount": str(dispute.amount),
            "currency": dispute.currency,
            "opened_at": dispute.opened_at.isoformat(),
            "data_source": dispute.data_source,
            "provider": self.provider_name,
        }

    async def refund_payment(self, payload: dict[str, Any]) -> dict[str, Any]:
        payment_ref = str(payload.get("payment_id", ""))
        conditions = [Payment.provider_payment_id == payment_ref]
        if _is_valid_uuid(payment_ref):
            conditions.append(Payment.id == payment_ref)
        stmt = select(Payment).where(or_(*conditions))
        payment = (await self.db.execute(stmt)).scalar_one_or_none()
        if not payment:
            raise ProviderError(
                f"Payment '{payment_ref}' not found", code="PAYMENT_NOT_FOUND", status_code=404
            )

        amount = Decimal(str(payload.get("amount", payment.amount)))
        if amount <= 0 or amount > payment.amount:
            raise ProviderError(
                "Refund amount must be positive and not exceed payment amount",
                code="INVALID_REFUND_AMOUNT",
                status_code=400,
            )

        provider_refund_id = payload.get("provider_refund_id") or f"REF-MOCK-{uuid4().hex[:12].upper()}"
        existing = (
            await self.db.execute(
                select(Refund).where(Refund.provider_refund_id == provider_refund_id)
            )
        ).scalar_one_or_none()
        if existing:
            return {
                "id": existing.provider_refund_id,
                "payment_id": payment.provider_payment_id,
                "amount": str(existing.amount),
                "currency": existing.currency,
                "status": existing.status,
                "data_source": existing.data_source,
                "provider": self.provider_name,
                "idempotent_replay": True,
            }

        refund = Refund(
            provider_refund_id=provider_refund_id,
            payment_id=payment.id,
            transaction_id=payment.transaction_id,
            amount=amount,
            currency=payment.currency,
            status="COMPLETED",
            reason=str(payload.get("reason", "Customer request")),
            data_source="SYNTHETIC",
        )
        self.db.add(refund)
        await self.db.flush()

        return {
            "id": refund.provider_refund_id,
            "payment_id": payment.provider_payment_id,
            "amount": str(refund.amount),
            "currency": refund.currency,
            "status": refund.status,
            "data_source": refund.data_source,
            "provider": self.provider_name,
            "idempotent_replay": False,
        }
