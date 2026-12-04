"""Independent System Search service for capability & execution introspection with RBAC."""

from datetime import datetime
from typing import Any

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ToolExecution, ToolRegistryEntry
from app.execution.guardrails import PermissionDeniedError


class SystemSearchService:
    """Introspects tool_registry and tool_executions with tenant & RBAC enforcement."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    def _require_permission(self, permissions: list[str] | None, required: str) -> None:
        perms = set(permissions or [])
        if "*" in perms or required in perms:
            return
        raise PermissionDeniedError(f"Missing required permission '{required}' for System Search")

    async def search_available_tools(
        self,
        *,
        query: str | None = None,
        category: str | None = None,
        service: str | None = None,
        executable_only: bool = False,
        tenant_id: str = "default",
        permissions: list[str] | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Find registered capabilities by keyword, category, service, or executable status."""
        self._require_permission(permissions, "system:read")
        stmt = select(ToolRegistryEntry).where(
            ToolRegistryEntry.enabled.is_(True),
            ToolRegistryEntry.tenant_scope.in_(["global", tenant_id]),
        )
        if service:
            stmt = stmt.where(ToolRegistryEntry.service == service)
        if category:
            stmt = stmt.where(ToolRegistryEntry.category == category)
        if executable_only:
            stmt = stmt.where(ToolRegistryEntry.executable.is_(True))
        if query:
            pat = f"%{query}%"
            stmt = stmt.where(
                or_(
                    ToolRegistryEntry.tool_id.ilike(pat),
                    ToolRegistryEntry.name.ilike(pat),
                    ToolRegistryEntry.description.ilike(pat),
                    ToolRegistryEntry.endpoint.ilike(pat),
                    ToolRegistryEntry.category.ilike(pat),
                )
            )

        rows = (
            await self.db.execute(
                stmt.order_by(ToolRegistryEntry.executable.desc(), ToolRegistryEntry.tool_id.asc()).limit(
                    min(100, max(1, limit))
                )
            )
        ).scalars().all()
        return [
            {
                "tool_id": r.tool_id,
                "name": r.name,
                "description": r.description,
                "service": r.service,
                "category": r.category,
                "http_method": r.http_method,
                "endpoint": r.endpoint,
                "risk_level": r.risk_level,
                "requires_approval": r.requires_approval,
                "required_permissions": r.required_permissions,
                "execution_status": r.execution_status,
                "execution_mode": r.execution_mode,
                "executable": r.executable,
            }
            for r in rows
        ]

    async def get_tool_details(
        self, tool_id: str, *, tenant_id: str = "default", permissions: list[str] | None = None
    ) -> dict[str, Any] | None:
        """Return schema, endpoint metadata, permissions, and executable status."""
        self._require_permission(permissions, "system:read")
        row = (
            await self.db.execute(
                select(ToolRegistryEntry).where(
                    ToolRegistryEntry.tool_id == tool_id,
                    ToolRegistryEntry.tenant_scope.in_(["global", tenant_id]),
                )
            )
        ).scalar_one_or_none()
        if not row:
            return None
        return {
            "tool_id": row.tool_id,
            "name": row.name,
            "description": row.description,
            "service": row.service,
            "category": row.category,
            "http_method": row.http_method,
            "endpoint": row.endpoint,
            "input_schema": row.input_schema,
            "output_schema": row.output_schema,
            "risk_level": row.risk_level,
            "requires_approval": row.requires_approval,
            "required_permissions": row.required_permissions,
            "execution_status": row.execution_status,
            "execution_mode": row.execution_mode,
            "executable": row.executable,
            "version": row.version,
        }

    async def list_tools_by_category(
        self, category: str, *, service: str | None = None, permissions: list[str] | None = None
    ) -> list[dict[str, Any]]:
        """List tools for a given category and optional service."""
        return await self.search_available_tools(
            category=category, service=service, permissions=permissions, limit=50
        )

    async def search_execution_logs(
        self,
        *,
        tenant_id: str = "default",
        permissions: list[str] | None = None,
        tool_id: str | None = None,
        status: str | None = None,
        correlation_id: str | None = None,
        since: datetime | None = None,
        limit: int = 25,
    ) -> list[dict[str, Any]]:
        """Search tenant-isolated execution logs with redacted outputs."""
        self._require_permission(permissions, "audit:read")
        stmt = select(ToolExecution).where(ToolExecution.tenant_id == tenant_id)
        if tool_id:
            stmt = stmt.where(ToolExecution.tool_id == tool_id)
        if status:
            stmt = stmt.where(ToolExecution.status == status.upper())
        if correlation_id:
            stmt = stmt.where(ToolExecution.correlation_id == correlation_id)
        if since:
            stmt = stmt.where(ToolExecution.created_at >= since)

        rows = (
            await self.db.execute(
                stmt.order_by(ToolExecution.created_at.desc()).limit(min(100, max(1, limit)))
            )
        ).scalars().all()
        return [
            {
                "execution_id": r.id,
                "correlation_id": r.correlation_id,
                "tool_id": r.tool_id,
                "service_name": r.service_name,
                "execution_mode": r.execution_mode,
                "status": r.status,
                "approval_status": r.approval_status,
                "duration_ms": r.duration_ms,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]

    async def get_execution_status(
        self, execution_id: str, *, tenant_id: str = "default", permissions: list[str] | None = None
    ) -> dict[str, Any] | None:
        """Return current execution state for an authorized tenant."""
        self._require_permission(permissions, "audit:read")
        row = (
            await self.db.execute(
                select(ToolExecution).where(
                    ToolExecution.id == execution_id,
                    ToolExecution.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not row:
            return None
        return {
            "execution_id": row.id,
            "tool_id": row.tool_id,
            "status": row.status,
            "approval_status": row.approval_status,
            "duration_ms": row.duration_ms,
            "created_at": row.created_at.isoformat(),
        }

    async def get_execution_details(
        self, execution_id: str, *, tenant_id: str = "default", permissions: list[str] | None = None
    ) -> dict[str, Any] | None:
        """Return permitted execution metadata and redacted arguments/results."""
        self._require_permission(permissions, "audit:read")
        row = (
            await self.db.execute(
                select(ToolExecution).where(
                    ToolExecution.id == execution_id,
                    ToolExecution.tenant_id == tenant_id,
                )
            )
        ).scalar_one_or_none()
        if not row:
            return None
        return {
            "execution_id": row.id,
            "correlation_id": row.correlation_id,
            "conversation_id": row.conversation_id,
            "tool_id": row.tool_id,
            "service_name": row.service_name,
            "execution_mode": row.execution_mode,
            "status": row.status,
            "approval_status": row.approval_status,
            "duration_ms": row.duration_ms,
            "retry_count": row.retry_count,
            "arguments_redacted": row.arguments_redacted,
            "result_redacted": row.result_redacted,
            "error_message": row.error_message,
            "created_at": row.created_at.isoformat(),
        }

    async def list_failed_executions(
        self, *, tenant_id: str = "default", permissions: list[str] | None = None, limit: int = 20
    ) -> list[dict[str, Any]]:
        """Find failed or blocked executions for diagnosis."""
        self._require_permission(permissions, "audit:read")
        stmt = (
            select(ToolExecution)
            .where(
                ToolExecution.tenant_id == tenant_id,
                ToolExecution.status.in_(["FAILED", "BLOCKED"]),
            )
            .order_by(ToolExecution.created_at.desc())
            .limit(min(100, max(1, limit)))
        )
        rows = (await self.db.execute(stmt)).scalars().all()
        return [
            {
                "execution_id": r.id,
                "correlation_id": r.correlation_id,
                "tool_id": r.tool_id,
                "status": r.status,
                "error_message": r.error_message,
                "duration_ms": r.duration_ms,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]

