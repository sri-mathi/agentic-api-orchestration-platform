"""Deterministic synthetic dataset generator (Faker + NumPy, fixed seed)."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import numpy as np
from faker import Faker
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.database.models import (
    Customer,
    Dispute,
    Invoice,
    Payment,
    Refund,
    Transaction,
)

TARGET_COUNTS = {
    "customers": 500,
    "invoices": 1000,
    "transactions": 10000,
    "payments": 500,
    "disputes": 100,
    "refunds": 200,
}


def seed_synthetic_dataset(db: Session, seed: int = 42) -> dict[str, int]:
    """Seed relationally consistent synthetic PayPal-shaped data.

    All generated rows carry data_source='SYNTHETIC'. Idempotent if already seeded.
    """
    existing_customers = db.execute(
        select(func.count(Customer.id)).where(Customer.data_source == "SYNTHETIC")
    ).scalar_one()
    if existing_customers >= TARGET_COUNTS["customers"]:
        return {
            "customers": existing_customers,
            "invoices": db.execute(select(func.count(Invoice.id)).where(Invoice.data_source == "SYNTHETIC")).scalar_one(),
            "transactions": db.execute(select(func.count(Transaction.id)).where(Transaction.data_source == "SYNTHETIC")).scalar_one(),
            "payments": db.execute(select(func.count(Payment.id)).where(Payment.data_source == "SYNTHETIC")).scalar_one(),
            "disputes": db.execute(select(func.count(Dispute.id)).where(Dispute.data_source == "SYNTHETIC")).scalar_one(),
            "refunds": db.execute(select(func.count(Refund.id)).where(Refund.data_source == "SYNTHETIC")).scalar_one(),
            "already_seeded": 1,
        }

    fake = Faker()
    Faker.seed(seed)
    rng = np.random.default_rng(seed)
    now = datetime.now(timezone.utc)

    # 1. Generate 500 Customers (including explicit demo references user_123 & customer_123)
    customers: list[Customer] = []
    special_refs = [
        ("user_123", "PP-CUST-USER123", "Alex Rivera", "alex.rivera@example.com"),
        ("customer_123", "PP-CUST-123", "Jordan Taylor", "jordan.taylor@example.com"),
    ]
    for idx in range(TARGET_COUNTS["customers"]):
        if idx < len(special_refs):
            ext_ref, prov_id, name, email = special_refs[idx]
        else:
            ext_ref = f"cust_{idx + 1:04d}"
            prov_id = f"PP-CUST-{idx + 1:05d}"
            name = fake.name()
            email = fake.unique.email()

        customers.append(
            Customer(
                id=str(uuid4()),
                external_ref=ext_ref,
                provider_customer_id=prov_id,
                name=name,
                email=email,
                country=str(rng.choice(["US", "GB", "DE", "CA", "AU"], p=[0.6, 0.15, 0.1, 0.1, 0.05])),
                data_source="SYNTHETIC",
                created_at=now - timedelta(days=int(rng.integers(30, 365))),
            )
        )
    db.bulk_save_objects(customers)
    db.flush()

    customer_ids = [c.id for c in customers]
    currencies = ["USD", "EUR", "GBP"]
    currency_probs = [0.75, 0.15, 0.10]

    # 2. Generate 1,000 Invoices
    invoices: list[Invoice] = []
    inv_statuses = ["PAID", "SENT", "DRAFT", "CANCELLED", "OVERDUE"]
    inv_probs = [0.55, 0.20, 0.10, 0.05, 0.10]
    for idx in range(TARGET_COUNTS["invoices"]):
        cust_id = customer_ids[idx % len(customer_ids)] if idx < 10 else str(rng.choice(customer_ids))
        issued = now - timedelta(days=int(rng.integers(1, 120)))
        amount = Decimal(str(round(float(rng.uniform(15.0, 2500.0)), 2)))
        invoices.append(
            Invoice(
                id=str(uuid4()),
                provider_invoice_id=f"INV2-SYN-{idx + 1:06d}",
                customer_id=cust_id,
                invoice_number=f"SYN-INV-{idx + 1:05d}",
                amount=amount,
                currency=str(rng.choice(currencies, p=currency_probs)),
                status=str(rng.choice(inv_statuses, p=inv_probs)),
                due_date=issued + timedelta(days=30),
                issued_at=issued,
                data_source="SYNTHETIC",
                raw_payload={"synthetic": True, "batch": "seed_v1"},
            )
        )
    db.bulk_save_objects(invoices)
    db.flush()

    # 3. Generate 10,000 Transactions (spread across last 90 days)
    transactions: list[Transaction] = []
    txn_statuses = ["COMPLETED", "PENDING", "FAILED", "REVERSED"]
    txn_probs = [0.82, 0.08, 0.07, 0.03]
    txn_types = ["EXPRESS_CHECKOUT", "INVOICE_PAYMENT", "SUBSCRIPTION", "DIRECT_PAYMENT"]
    for idx in range(TARGET_COUNTS["transactions"]):
        cust_id = str(rng.choice(customer_ids))
        occurred = now - timedelta(
            days=int(rng.integers(0, 90)),
            hours=int(rng.integers(0, 24)),
            minutes=int(rng.integers(0, 60)),
        )
        amount = Decimal(str(round(float(rng.lognormal(mean=4.2, sigma=0.8)), 2)))
        transactions.append(
            Transaction(
                id=str(uuid4()),
                provider_transaction_id=f"TXN-SYN-{idx + 1:07d}",
                customer_id=cust_id,
                amount=amount,
                currency=str(rng.choice(currencies, p=currency_probs)),
                status=str(rng.choice(txn_statuses, p=txn_probs)),
                transaction_type=str(rng.choice(txn_types)),
                occurred_at=occurred,
                data_source="SYNTHETIC",
                raw_payload={"synthetic": True},
            )
        )
    db.bulk_save_objects(transactions)
    db.flush()

    # 4. Generate 500 Payments linked to first 500 completed/valid transactions
    payments: list[Payment] = []
    for idx in range(TARGET_COUNTS["payments"]):
        txn = transactions[idx]
        payments.append(
            Payment(
                id=str(uuid4()),
                provider_payment_id=f"PAY-SYN-{idx + 1:06d}",
                customer_id=txn.customer_id,
                transaction_id=txn.id,
                amount=txn.amount,
                currency=txn.currency,
                status="CAPTURED" if txn.status == "COMPLETED" else "PENDING",
                payment_method=str(rng.choice(["PAYPAL", "CARD", "PAY_LATER"])),
                data_source="SYNTHETIC",
                created_at=txn.occurred_at,
            )
        )
    db.bulk_save_objects(payments)
    db.flush()

    # 5. Generate 100 Disputes (first 3 explicitly OPEN for user_123)
    disputes: list[Dispute] = []
    dispute_reasons = [
        "MERCHANDISE_OR_SERVICE_NOT_RECEIVED",
        "UNAUTHORIZED_TRANSACTION",
        "MERCHANDISE_OR_SERVICE_NOT_AS_DESCRIBED",
        "DUPLICATE_TRANSACTION",
    ]
    dispute_statuses = ["OPEN", "UNDER_REVIEW", "RESOLVED", "WAITING_FOR_BUYER_RESPONSE"]
    for idx in range(TARGET_COUNTS["disputes"]):
        if idx < 3:
            cust_id = customers[0].id  # user_123
            pay_id = payments[idx].id
            status = "OPEN"
            amount = Decimal("149.99") if idx == 0 else Decimal("75.50")
            currency = "USD"
        else:
            pay = payments[idx]
            cust_id = pay.customer_id
            pay_id = pay.id
            status = str(rng.choice(dispute_statuses, p=[0.35, 0.25, 0.30, 0.10]))
            amount = pay.amount
            currency = pay.currency

        opened = now - timedelta(days=int(rng.integers(1, 45)))
        disputes.append(
            Dispute(
                id=str(uuid4()),
                provider_dispute_id=f"PP-D-SYN-{idx + 1:05d}",
                customer_id=cust_id,
                payment_id=pay_id,
                reason=str(rng.choice(dispute_reasons)),
                status=status,
                amount=amount,
                currency=currency,
                data_source="SYNTHETIC",
                opened_at=opened,
                resolved_at=(opened + timedelta(days=5)) if status == "RESOLVED" else None,
            )
        )
    db.bulk_save_objects(disputes)
    db.flush()

    # 6. Generate 200 Refunds linked to payments
    refunds: list[Refund] = []
    refund_reasons = [
        "Customer requested cancellation",
        "Item out of stock",
        "Partial return",
        "Duplicate billing adjustment",
    ]
    for idx in range(TARGET_COUNTS["refunds"]):
        pay = payments[idx]
        refund_amt = (pay.amount * Decimal("0.5")).quantize(Decimal("0.01"))
        if refund_amt <= 0:
            refund_amt = Decimal("1.00")
        refunds.append(
            Refund(
                id=str(uuid4()),
                provider_refund_id=f"REF-SYN-{idx + 1:06d}",
                payment_id=pay.id,
                transaction_id=pay.transaction_id,
                amount=refund_amt,
                currency=pay.currency,
                status=str(rng.choice(["COMPLETED", "PENDING"], p=[0.9, 0.1])),
                reason=str(rng.choice(refund_reasons)),
                data_source="SYNTHETIC",
                created_at=pay.created_at + timedelta(days=1),
            )
        )
    db.bulk_save_objects(refunds)
    db.commit()

    return {
        "customers": len(customers),
        "invoices": len(invoices),
        "transactions": len(transactions),
        "payments": len(payments),
        "disputes": len(disputes),
        "refunds": len(refunds),
        "already_seeded": 0,
    }

