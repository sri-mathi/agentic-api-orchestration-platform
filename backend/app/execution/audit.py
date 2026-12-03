"""Redaction and execution audit persistence for tool_executions."""

from typing import Any
from uuid import uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ToolExecution

SENSITIVE_KEYS = {
    "password",
    "token",
    "access_token",
    "refresh_token",
    "secret",
    "client_secret",
    "api_key",
    "apikey",
    "authorization",
    "auth_token",
    "ssn",
    "credit_card",
    "cvv",
    "pin",
}


def redact_payload(data: Any, depth: int = 0) -> Any:
    """Recursively redact sensitive keys and bearer tokens from dicts/lists."""
    if depth > 6:
        return "[TRUNCATED]"
    if isinstance(data, dict):
        redacted: dict[str, Any] = {}
        for k, v in data.items():
            if any(s in str(k).lower() for s in SENSITIVE_KEYS):
                redacted[k] = "***REDACTED***"
            else:
                redacted[k] = redact_payload(v, depth + 1)
        return redacted
    if isinstance(data, list):
        return [redact_payload(item, depth + 1) for item in data[:50]]
    if isinstance(data, str) and data.lower().startswith("bearer "):
        return "Bearer ***REDACTED***"
    return data


async def record_tool_execution(
    db: AsyncSession,
    *,
    correlation_id: str,
    conversation_id: str | None,
    tenant_id: str,
    user_id: str,
    tool_id: str,
    service_name: str,
    execution_mode: str,
    status: str,
    arguments: dict[str, Any] | None,
    result: dict[str, Any] | None,
    error_message: str | None = None,
    duration_ms: int = 0,
    retry_count: int = 0,
    approval_status: str = "not_required",
    trace_id: str | None = None,
    idempotency_key: str | None = None,
) -> ToolExecution:
    """Persist a redacted execution audit record into tool_executions."""
    entry = ToolExecution(
        id=str(uuid4()),
        correlation_id=correlation_id,
        conversation_id=conversation_id,
        tenant_id=tenant_id,
        user_id=user_id,
        tool_id=tool_id,
        service_name=service_name,
        execution_mode=execution_mode,
        status=status,
        arguments_redacted=redact_payload(arguments) if arguments is not None else None,
        result_redacted=redact_payload(result) if result is not None else None,
        error_message=error_message[:1000] if error_message else None,
        duration_ms=duration_ms,
        retry_count=retry_count,
        approval_status=approval_status,
        trace_id=trace_id,
        idempotency_key=idempotency_key,
    )
    db.add(entry)
    await db.flush()
    return entry

