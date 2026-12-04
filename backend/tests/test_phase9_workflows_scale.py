"""Phase 9 verification tests: chained multi-step financial workflows."""

from uuid import uuid4

import pytest

from app.database.connection import AsyncSessionLocal
from app.execution.executor import UniversalToolExecutor
from app.execution.guardrails import (
    ApprovalRequiredError,
    PermissionDeniedError,
    UserContext,
    ValidationFailedError,
)
from app.registry.registry import ToolRegistryService


@pytest.mark.asyncio
async def test_multi_step_financial_workflows() -> None:
    """Verify 3 chained multi-step financial & audit workflows end-to-end."""
    async with AsyncSessionLocal() as db:
        reg = ToolRegistryService(db)
        executor = UniversalToolExecutor(db)
        ctx_unapproved = UserContext(
            user_id="user_123",
            tenant_id="default",
            permissions=["invoice:create", "invoice:read", "dispute:read", "analytics:read", "audit:read"],
            approved=False,
        )
        ctx_approved = UserContext(
            user_id="user_123",
            tenant_id="default",
            permissions=["invoice:create", "invoice:read", "dispute:read", "analytics:read", "audit:read"],
            approved=True,
            idempotency_key=f"wf-inv-{uuid4().hex[:8]}",
        )

        # Workflow 1: Create Invoice (HITL blocked -> approved) -> Get Invoice (verify persisted)
        create_tool = await reg.get_tool("paypal_create_invoice")
        get_inv_tool = await reg.get_tool("paypal_get_invoice")
        with pytest.raises(ApprovalRequiredError):
            await executor.execute(create_tool, {"customer_id": "customer_123", "amount": 50.0}, ctx_unapproved)

        created = await executor.execute(
            create_tool, {"customer_id": "customer_123", "amount": 50.0, "currency": "USD"}, ctx_approved
        )
        assert created["status"] == "SUCCESS"
        inv_id = created["result"]["id"]

        fetched_inv = await executor.execute(get_inv_tool, {"invoice_id": inv_id}, ctx_unapproved)
        assert fetched_inv["status"] == "SUCCESS"
        assert fetched_inv["result"]["id"] == inv_id
        assert fetched_inv["result"]["amount"] == "50.00"

        # Workflow 2: List Open Disputes for user_123 -> Get Dispute Details
        list_disp_tool = await reg.get_tool("paypal_list_disputes")
        get_disp_tool = await reg.get_tool("paypal_get_dispute")
        disputes = await executor.execute(
            list_disp_tool, {"customer_ref": "user_123", "status": "OPEN"}, ctx_unapproved
        )
        assert disputes["status"] == "SUCCESS"
        assert disputes["result"]["total"] >= 1
        first_dispute_id = disputes["result"]["items"][0]["id"]

        disp_detail = await executor.execute(get_disp_tool, {"id": first_dispute_id}, ctx_unapproved)
        assert disp_detail["status"] == "SUCCESS"
        assert disp_detail["result"]["id"] == first_dispute_id

        # Workflow 3: Deterministic SQL Sales Analytics -> System Search Execution Audit
        sales_tool = await reg.get_tool("analytics_total_sales")
        sys_exec_tool = await reg.get_tool("system_search_executions")
        sales = await executor.execute(sales_tool, {}, ctx_unapproved)
        assert sales["status"] == "SUCCESS"
        assert len(sales["result"]["totals_by_currency"]) >= 1

        audit_logs = await executor.execute(sys_exec_tool, {"limit": 5}, ctx_unapproved)
        assert audit_logs["status"] == "SUCCESS"
        assert audit_logs["result"]["count"] >= 1


@pytest.mark.asyncio
async def test_workflow_failure_and_recovery() -> None:
    """Verify deterministic failure handling and recovery across RBAC, validation, and idempotency."""
    async with AsyncSessionLocal() as db:
        reg = ToolRegistryService(db)
        executor = UniversalToolExecutor(db)
        create_tool = await reg.get_tool("paypal_create_invoice")
        sys_exec_tool = await reg.get_tool("system_search_executions")

        # 1. RBAC permission denial -> recovery with granted permission
        ctx_no_perm = UserContext(
            user_id="user_123",
            tenant_id="default",
            permissions=["invoice:read"],
            approved=True,
        )
        with pytest.raises(PermissionDeniedError):
            await executor.execute(create_tool, {"customer_id": "customer_123", "amount": 25.0}, ctx_no_perm)

        # 2. Schema validation failure (missing required field / bad type) -> recovery with valid args
        idem_key = f"wf-rec-{uuid4().hex[:8]}"
        ctx_valid = UserContext(
            user_id="user_123",
            tenant_id="default",
            permissions=["invoice:create", "invoice:read", "audit:read"],
            approved=True,
            idempotency_key=idem_key,
        )
        with pytest.raises(ValidationFailedError):
            await executor.execute(create_tool, {"customer_id": "customer_123", "amount": "not-a-number"}, ctx_valid)

        # 3. Retry with valid payload succeeds, and duplicate replay with same idempotency_key returns same invoice
        first_run = await executor.execute(
            create_tool, {"customer_id": "customer_123", "amount": 25.0, "currency": "USD"}, ctx_valid
        )
        assert first_run["status"] == "SUCCESS"
        replay_run = await executor.execute(
            create_tool, {"customer_id": "customer_123", "amount": 25.0, "currency": "USD"}, ctx_valid
        )
        assert replay_run["status"] == "SUCCESS"
        assert replay_run["result"]["id"] == first_run["result"]["id"]

        # 4. Audit log captures both blocked/failed attempts and successful recovery
        ctx_audit = UserContext(
            user_id="user_123",
            tenant_id="default",
            permissions=["audit:read"],
            approved=True,
        )
        audit = await executor.execute(sys_exec_tool, {"tool_id": "paypal_create_invoice", "limit": 10}, ctx_audit)
        assert audit["status"] == "SUCCESS"
        assert audit["result"]["count"] >= 2

