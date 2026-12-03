"""FastAPI router for Universal Tool Registry inspection, lifecycle, and execution testing."""

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_db
from app.database.models import ToolExecution
from app.execution.executor import UniversalToolExecutor
from app.execution.guardrails import (
    ApprovalRequiredError,
    GuardrailError,
    UserContext,
)
from app.providers.base import ProviderError
from app.providers.service_registry import get_service_provider_registry
from app.registry.importer import load_all_paypal_specs
from app.registry.models import (
    ToolDefinitionResponse,
    ToolLifecycleUpdateRequest,
    ToolListResponse,
    ToolStatsResponse,
    ToolTestRequest,
    ToolToggleRequest,
)
from app.registry.registry import ToolRegistryService

router = APIRouter(prefix="/api/tools", tags=["tool-registry"])


@router.get("/stats", response_model=ToolStatsResponse)
async def get_tool_stats(db: AsyncSession = Depends(get_db)) -> ToolStatsResponse:
    """Return aggregate counts across lifecycle states, modes, and services."""
    service = ToolRegistryService(db)
    stats = await service.get_stats()
    return ToolStatsResponse(**stats)


@router.get("/services")
async def list_configured_services() -> dict[str, Any]:
    """List external REST service providers registered in ServiceProviderRegistry."""
    registry = get_service_provider_registry()
    return {"services": registry.list_services()}


@router.get("/executions")
async def list_tool_executions(
    tool_id: str | None = Query(default=None),
    service_name: str | None = Query(default=None),
    exec_status: str | None = Query(default=None, alias="status"),
    tenant_id: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Search redacted execution audit history."""
    stmt = select(ToolExecution)
    if tool_id:
        stmt = stmt.where(ToolExecution.tool_id == tool_id)
    if service_name:
        stmt = stmt.where(ToolExecution.service_name == service_name)
    if exec_status:
        stmt = stmt.where(ToolExecution.status == exec_status.upper())
    if tenant_id:
        stmt = stmt.where(ToolExecution.tenant_id == tenant_id)

    rows = (
        await db.execute(stmt.order_by(ToolExecution.created_at.desc()).limit(limit))
    ).scalars().all()
    return {
        "items": [
            {
                "id": r.id,
                "correlation_id": r.correlation_id,
                "tenant_id": r.tenant_id,
                "user_id": r.user_id,
                "tool_id": r.tool_id,
                "service_name": r.service_name,
                "execution_mode": r.execution_mode,
                "status": r.status,
                "approval_status": r.approval_status,
                "duration_ms": r.duration_ms,
                "retry_count": r.retry_count,
                "arguments_redacted": r.arguments_redacted,
                "result_redacted": r.result_redacted,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        "count": len(rows),
    }


@router.get("", response_model=ToolListResponse)
async def list_tools(
    service: str | None = Query(default=None),
    category: str | None = Query(default=None),
    executable: bool | None = Query(default=None),
    enabled: bool | None = Query(default=None),
    execution_status: str | None = Query(default=None),
    execution_mode: str | None = Query(default=None),
    risk_level: str | None = Query(default=None),
    search: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
) -> ToolListResponse:
    """List registered tool definitions with filtering and pagination."""
    registry = ToolRegistryService(db)
    result = await registry.list_tools(
        service=service,
        category=category,
        executable=executable,
        enabled=enabled,
        execution_status=execution_status,
        execution_mode=execution_mode,
        risk_level=risk_level,
        search=search,
        page=page,
        page_size=page_size,
    )
    return ToolListResponse(**result)


@router.post("/import")
async def import_paypal_specs(db: AsyncSession = Depends(get_db)) -> dict:
    """Re-import official PayPal OpenAPI specifications into the Tool Registry."""
    specs_dir = Path(__file__).resolve().parents[3] / "data" / "paypal_specs"
    if not specs_dir.exists():
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="PayPal OpenAPI specs directory not found",
        )
    tools = load_all_paypal_specs(specs_dir)
    registry = ToolRegistryService(db)
    await registry.bulk_upsert(tools)
    stats = await registry.get_stats()
    return {"status": "imported", **stats}


@router.get("/{tool_id}", response_model=ToolDefinitionResponse)
async def get_tool(tool_id: str, db: AsyncSession = Depends(get_db)) -> ToolDefinitionResponse:
    """Fetch full metadata and schemas for a single registered tool."""
    registry = ToolRegistryService(db)
    entry = await registry.get_tool(tool_id)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool '{tool_id}' not found",
        )
    return ToolDefinitionResponse.model_validate(entry)


@router.patch("/{tool_id}/status", response_model=ToolDefinitionResponse)
async def toggle_tool_status(
    tool_id: str,
    body: ToolToggleRequest,
    db: AsyncSession = Depends(get_db),
) -> ToolDefinitionResponse:
    """Enable or disable a registered tool."""
    registry = ToolRegistryService(db)
    entry = await registry.set_enabled(tool_id, body.enabled)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool '{tool_id}' not found",
        )
    return ToolDefinitionResponse.model_validate(entry)


@router.patch("/{tool_id}/lifecycle", response_model=ToolDefinitionResponse)
async def update_tool_lifecycle(
    tool_id: str,
    body: ToolLifecycleUpdateRequest,
    x_admin_role: str | None = Header(default=None, alias="X-Admin-Role"),
    db: AsyncSession = Depends(get_db),
) -> ToolDefinitionResponse:
    """Promote or change tool lifecycle state (requires admin authorization)."""
    if x_admin_role != "admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Admin role required to modify tool lifecycle",
        )
    registry = ToolRegistryService(db)
    entry = await registry.update_lifecycle(tool_id, body)
    if not entry:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool '{tool_id}' not found",
        )
    return ToolDefinitionResponse.model_validate(entry)


@router.post("/{tool_id}/test")
async def test_tool_execution(
    tool_id: str,
    body: ToolTestRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Execute a testing or implemented tool through the UniversalToolExecutor."""
    registry = ToolRegistryService(db)
    tool = await registry.get_tool(tool_id)
    if not tool:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Tool '{tool_id}' not found",
        )

    executor = UniversalToolExecutor(db)
    ctx = UserContext(
        user_id=body.user_id,
        tenant_id=body.tenant_id,
        permissions=body.permissions,
        approved=body.approved,
        environment="development",
    )
    try:
        return await executor.execute(tool, body.arguments, ctx)
    except ApprovalRequiredError as exc:
        raise HTTPException(
            status_code=status.HTTP_202_ACCEPTED,
            detail={"code": exc.code, "message": exc.message},
        )
    except GuardrailError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message, "details": exc.details},
        )
    except ProviderError as exc:
        raise HTTPException(
            status_code=exc.status_code,
            detail={"code": exc.code, "message": exc.message},
        )
