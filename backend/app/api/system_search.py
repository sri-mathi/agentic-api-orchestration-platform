"""FastAPI router for Independent System Search (capabilities & execution logs)."""

from typing import Any

from fastapi import APIRouter, Depends, Header, HTTPException, Query, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_db
from app.execution.guardrails import PermissionDeniedError
from app.tools.system_search import SystemSearchService

router = APIRouter(prefix="/api/system-search", tags=["system-search"])


def _parse_perms(x_permissions: str | None) -> list[str]:
    if not x_permissions:
        return ["system:read", "audit:read"]
    return [p.strip() for p in x_permissions.split(",") if p.strip()]


@router.get("/tools")
async def search_tools(
    query: str | None = Query(default=None),
    category: str | None = Query(default=None),
    service: str | None = Query(default=None),
    executable_only: bool = Query(default=False),
    tenant_id: str = Query(default="default"),
    x_permissions: str | None = Header(default=None, alias="X-Permissions"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Search registered platform capabilities."""
    svc = SystemSearchService(db)
    try:
        items = await svc.search_available_tools(
            query=query,
            category=category,
            service=service,
            executable_only=executable_only,
            tenant_id=tenant_id,
            permissions=_parse_perms(x_permissions),
        )
        return {"items": items, "count": len(items)}
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.message)


@router.get("/tools/{tool_id}")
async def get_tool_details(
    tool_id: str,
    tenant_id: str = Query(default="default"),
    x_permissions: str | None = Header(default=None, alias="X-Permissions"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return full capability metadata and schemas."""
    svc = SystemSearchService(db)
    try:
        details = await svc.get_tool_details(
            tool_id, tenant_id=tenant_id, permissions=_parse_perms(x_permissions)
        )
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.message)
    if not details:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Tool not found")
    return details


@router.get("/executions/failed")
async def list_failed_executions(
    tenant_id: str = Query(default="default"),
    limit: int = Query(default=20, ge=1, le=100),
    x_permissions: str | None = Header(default=None, alias="X-Permissions"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Find failed or blocked executions for diagnosis."""
    svc = SystemSearchService(db)
    try:
        items = await svc.list_failed_executions(
            tenant_id=tenant_id, permissions=_parse_perms(x_permissions), limit=limit
        )
        return {"items": items, "count": len(items)}
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.message)


@router.get("/executions")
async def search_executions(
    tool_id: str | None = Query(default=None),
    exec_status: str | None = Query(default=None, alias="status"),
    correlation_id: str | None = Query(default=None),
    tenant_id: str = Query(default="default"),
    limit: int = Query(default=25, ge=1, le=100),
    x_permissions: str | None = Header(default=None, alias="X-Permissions"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Search authorized execution history."""
    svc = SystemSearchService(db)
    try:
        items = await svc.search_execution_logs(
            tenant_id=tenant_id,
            permissions=_parse_perms(x_permissions),
            tool_id=tool_id,
            status=exec_status,
            correlation_id=correlation_id,
            limit=limit,
        )
        return {"items": items, "count": len(items)}
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.message)


@router.get("/executions/{execution_id}")
async def get_execution_details(
    execution_id: str,
    tenant_id: str = Query(default="default"),
    x_permissions: str | None = Header(default=None, alias="X-Permissions"),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Return redacted execution details for an authorized tenant."""
    svc = SystemSearchService(db)
    try:
        details = await svc.get_execution_details(
            execution_id, tenant_id=tenant_id, permissions=_parse_perms(x_permissions)
        )
    except PermissionDeniedError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=exc.message)
    if not details:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Execution not found")
    return details

