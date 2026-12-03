"""Unified UniversalToolExecutor routing generic_rest, custom_adapter, and internal tools."""

import time
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ToolExecution, ToolRegistryEntry, Transaction
from app.execution.audit import record_tool_execution
from app.execution.generic_rest import GenericRestExecutor
from app.execution.guardrails import (
    ApprovalRequiredError,
    ExecutionBlockedError,
    GuardrailError,
    UserContext,
    enforce_pre_execution_guardrails,
)
from app.providers.factory import get_payment_provider
from app.providers.service_registry import ServiceProviderRegistry


class UniversalToolExecutor:
    """Service-agnostic execution engine independent of LangGraph."""

    def __init__(
        self,
        db: AsyncSession,
        provider_registry: ServiceProviderRegistry | None = None,
    ) -> None:
        self.db = db
        self.generic_rest = GenericRestExecutor(provider_registry=provider_registry)

    async def execute(
        self,
        tool: ToolRegistryEntry | None,
        arguments: dict[str, Any],
        user_context: UserContext,
    ) -> dict[str, Any]:
        """Execute a registered tool after deterministic guardrails and record redacted audit."""
        start = time.perf_counter()
        tool_id = tool.tool_id if tool else "unknown"
        service_name = tool.service if tool else "unknown"
        exec_mode = tool.execution_mode if tool else "none"
        approval_status = (
            "approved"
            if (tool and (tool.requires_approval or tool.risk_level == "high") and user_context.approved)
            else "not_required"
        )
        retry_count = 0

        try:
            enforce_pre_execution_guardrails(tool, arguments, user_context)
            assert tool is not None

            if user_context.idempotency_key:
                existing_exec = (
                    await self.db.execute(
                        select(ToolExecution).where(
                            ToolExecution.idempotency_key == user_context.idempotency_key,
                            ToolExecution.status == "SUCCESS",
                        )
                    )
                ).scalar_one_or_none()
                if existing_exec:
                    return {
                        "status": "SUCCESS",
                        "tool_id": tool_id,
                        "service": service_name,
                        "execution_mode": exec_mode,
                        "duration_ms": 0,
                        "retry_count": 0,
                        "idempotent_replay": True,
                        "result": existing_exec.result_redacted,
                    }

            if tool.execution_mode == "generic_rest":
                result, retry_count = await self.generic_rest.execute(
                    tool, arguments, idempotency_key=user_context.idempotency_key
                )
            elif tool.execution_mode == "custom_adapter":
                result = await self._execute_custom_adapter(tool, arguments, user_context)
            elif tool.execution_mode == "internal":
                result = await self._execute_internal_tool(tool, arguments, user_context)
            else:
                raise ExecutionBlockedError(f"Unsupported execution_mode: {tool.execution_mode}")

            duration_ms = int((time.perf_counter() - start) * 1000)
            await record_tool_execution(
                self.db,
                correlation_id=user_context.correlation_id,
                conversation_id=user_context.conversation_id,
                tenant_id=user_context.tenant_id,
                user_id=user_context.user_id,
                tool_id=tool_id,
                service_name=service_name,
                execution_mode=exec_mode,
                status="SUCCESS",
                arguments=arguments,
                result=result,
                duration_ms=duration_ms,
                retry_count=retry_count,
                approval_status=approval_status,
                idempotency_key=user_context.idempotency_key,
            )
            return {
                "status": "SUCCESS",
                "tool_id": tool_id,
                "service": service_name,
                "execution_mode": exec_mode,
                "duration_ms": duration_ms,
                "retry_count": retry_count,
                "result": result,
            }

        except ApprovalRequiredError as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            await record_tool_execution(
                self.db,
                correlation_id=user_context.correlation_id,
                conversation_id=user_context.conversation_id,
                tenant_id=user_context.tenant_id,
                user_id=user_context.user_id,
                tool_id=tool_id,
                service_name=service_name,
                execution_mode=exec_mode,
                status="APPROVAL_REQUIRED",
                arguments=arguments,
                result=None,
                error_message=exc.message,
                duration_ms=duration_ms,
                approval_status="pending",
            )
            raise

        except GuardrailError as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            await record_tool_execution(
                self.db,
                correlation_id=user_context.correlation_id,
                conversation_id=user_context.conversation_id,
                tenant_id=user_context.tenant_id,
                user_id=user_context.user_id,
                tool_id=tool_id,
                service_name=service_name,
                execution_mode=exec_mode,
                status="BLOCKED",
                arguments=arguments,
                result=None,
                error_message=exc.message,
                duration_ms=duration_ms,
                approval_status=approval_status,
            )
            raise

        except Exception as exc:
            duration_ms = int((time.perf_counter() - start) * 1000)
            await record_tool_execution(
                self.db,
                correlation_id=user_context.correlation_id,
                conversation_id=user_context.conversation_id,
                tenant_id=user_context.tenant_id,
                user_id=user_context.user_id,
                tool_id=tool_id,
                service_name=service_name,
                execution_mode=exec_mode,
                status="FAILED",
                arguments=arguments,
                result=None,
                error_message=str(exc),
                duration_ms=duration_ms,
                retry_count=retry_count,
                approval_status=approval_status,
            )
            raise

    async def _execute_custom_adapter(
        self, tool: ToolRegistryEntry, arguments: dict[str, Any], user_context: UserContext
    ) -> dict[str, Any]:
        """Route specialized PayPal operations through PaymentProvider (Mock or Sandbox)."""
        provider = get_payment_provider(self.db)
        tid = tool.tool_id
        if tid == "paypal_create_invoice":
            payload = dict(arguments)
            if user_context.idempotency_key:
                payload.setdefault("idempotency_key", user_context.idempotency_key)
            return await provider.create_invoice(payload)
        if tid == "paypal_list_invoices":
            return await provider.list_invoices(arguments)
        if tid == "paypal_get_invoice":
            return await provider.get_invoice(str(arguments["invoice_id"]))
        if tid == "paypal_list_disputes":
            return await provider.list_disputes(arguments)
        if tid == "paypal_get_dispute":
            return await provider.get_dispute(str(arguments.get("id") or arguments.get("dispute_id")))
        if tid == "paypal_list_transactions":
            return await provider.list_transactions(arguments)
        if tid == "paypal_refund_payment":
            payload = dict(arguments)
            if "capture_id" in payload and "payment_id" not in payload:
                payload["payment_id"] = payload["capture_id"]
            if user_context.idempotency_key:
                payload.setdefault("idempotency_key", user_context.idempotency_key)
            return await provider.refund_payment(payload)
        raise ExecutionBlockedError(f"No custom adapter mapped for '{tid}'")

    async def _execute_internal_tool(
        self, tool: ToolRegistryEntry, arguments: dict[str, Any], user_context: UserContext
    ) -> dict[str, Any]:
        """Execute deterministic internal platform tools (Analytics, System Search, RAG)."""
        tid = tool.tool_id
        if tid == "analytics_total_sales":
            now = datetime.now(timezone.utc)
            start_dt = (
                datetime.fromisoformat(arguments["start_date"]).replace(tzinfo=timezone.utc)
                if arguments.get("start_date")
                else now - timedelta(days=30)
            )
            end_dt = (
                datetime.fromisoformat(arguments["end_date"]).replace(tzinfo=timezone.utc)
                if arguments.get("end_date")
                else now
            )
            stmt = (
                select(
                    Transaction.currency,
                    func.sum(Transaction.amount).label("total_sales"),
                    func.count(Transaction.id).label("transaction_count"),
                )
                .where(
                    Transaction.status == "COMPLETED",
                    Transaction.occurred_at >= start_dt,
                    Transaction.occurred_at < end_dt,
                )
                .group_by(Transaction.currency)
            )
            if arguments.get("currency"):
                stmt = stmt.where(Transaction.currency == str(arguments["currency"]).upper())
            rows = (await self.db.execute(stmt)).all()
            return {
                "metric": "completed_gross_sales_before_refunds",
                "start_date": start_dt.isoformat(),
                "end_date": end_dt.isoformat(),
                "totals_by_currency": [
                    {
                        "currency": r.currency,
                        "total_sales": str(r.total_sales),
                        "transaction_count": r.transaction_count,
                    }
                    for r in rows
                ],
            }

        if tid == "system_search_tools":
            stmt = select(ToolRegistryEntry).where(ToolRegistryEntry.enabled.is_(True))
            if arguments.get("category"):
                stmt = stmt.where(ToolRegistryEntry.category == arguments["category"])
            if arguments.get("executable_only"):
                stmt = stmt.where(ToolRegistryEntry.executable.is_(True))
            if arguments.get("query"):
                q = f"%{arguments['query']}%"
                stmt = stmt.where(
                    ToolRegistryEntry.name.ilike(q) | ToolRegistryEntry.description.ilike(q)
                )
            rows = (await self.db.execute(stmt.limit(20))).scalars().all()
            return {
                "tools": [
                    {
                        "tool_id": r.tool_id,
                        "name": r.name,
                        "service": r.service,
                        "category": r.category,
                        "execution_status": r.execution_status,
                        "execution_mode": r.execution_mode,
                        "required_permissions": r.required_permissions,
                    }
                    for r in rows
                ]
            }

        if tid == "system_search_executions":
            stmt = select(ToolExecution).where(ToolExecution.tenant_id == user_context.tenant_id)
            if arguments.get("tool_id"):
                stmt = stmt.where(ToolExecution.tool_id == arguments["tool_id"])
            if arguments.get("status"):
                stmt = stmt.where(ToolExecution.status == str(arguments["status"]).upper())
            limit = min(50, max(1, int(arguments.get("limit", 10))))
            rows = (
                await self.db.execute(stmt.order_by(ToolExecution.created_at.desc()).limit(limit))
            ).scalars().all()
            return {
                "executions": [
                    {
                        "id": r.id,
                        "tool_id": r.tool_id,
                        "status": r.status,
                        "duration_ms": r.duration_ms,
                        "error_message": r.error_message,
                        "created_at": r.created_at.isoformat(),
                    }
                    for r in rows
                ]
            }

        if tid == "rag_query_docs":
            return {
                "status": "rag_ready_in_phase_6",
                "query": arguments.get("query", ""),
                "citations": [],
            }

        raise ExecutionBlockedError(f"Unknown internal tool '{tid}'")
