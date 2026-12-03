"""PostgreSQL-backed Universal Tool Registry service."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import ToolRegistryEntry
from app.registry.models import ToolDefinitionCreate, ToolLifecycleUpdateRequest


class ToolRegistryService:
    """Canonical CRUD, filtering, lifecycle promotion, pagination, and stats."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def upsert_tool(self, tool: ToolDefinitionCreate) -> ToolRegistryEntry:
        """Idempotently register or update a tool definition by tool_id."""
        now = datetime.now(timezone.utc)
        is_executable = tool.execution_status in ("testing", "implemented") and tool.enabled
        stmt = (
            pg_insert(ToolRegistryEntry)
            .values(
                id=str(uuid4()),
                tool_id=tool.tool_id,
                name=tool.name,
                description=tool.description,
                service=tool.service,
                category=tool.category,
                operation_id=tool.operation_id,
                http_method=tool.http_method.upper(),
                endpoint=tool.endpoint,
                input_schema=tool.input_schema,
                output_schema=tool.output_schema,
                parameter_metadata=tool.parameter_metadata,
                auth_type=tool.auth_type,
                execution_mode=tool.execution_mode,
                execution_status=tool.execution_status,
                risk_level=tool.risk_level,
                requires_approval=tool.requires_approval,
                required_permissions=tool.required_permissions,
                handler=tool.handler,
                version=tool.version,
                enabled=tool.enabled,
                executable=is_executable,
                tenant_scope=tool.tenant_scope,
                timeout_seconds=tool.timeout_seconds,
                retry_config=tool.retry_config,
                metadata_extra=tool.metadata_extra,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_update(
                index_elements=["tool_id"],
                set_={
                    "name": tool.name,
                    "description": tool.description,
                    "service": tool.service,
                    "category": tool.category,
                    "operation_id": tool.operation_id,
                    "http_method": tool.http_method.upper(),
                    "endpoint": tool.endpoint,
                    "input_schema": tool.input_schema,
                    "output_schema": tool.output_schema,
                    "parameter_metadata": tool.parameter_metadata,
                    "auth_type": tool.auth_type,
                    "execution_mode": tool.execution_mode,
                    "execution_status": tool.execution_status,
                    "risk_level": tool.risk_level,
                    "requires_approval": tool.requires_approval,
                    "required_permissions": tool.required_permissions,
                    "handler": tool.handler,
                    "version": tool.version,
                    "enabled": tool.enabled,
                    "executable": is_executable,
                    "tenant_scope": tool.tenant_scope,
                    "timeout_seconds": tool.timeout_seconds,
                    "retry_config": tool.retry_config,
                    "metadata_extra": tool.metadata_extra,
                    "updated_at": now,
                },
            )
        )
        await self.db.execute(stmt)
        await self.db.flush()
        return await self.get_tool(tool.tool_id)  # type: ignore[return-value]

    async def bulk_upsert(self, tools: list[ToolDefinitionCreate]) -> int:
        """Upsert a batch of tool definitions."""
        for tool in tools:
            await self.upsert_tool(tool)
        return len(tools)

    async def get_tool(self, tool_id: str) -> ToolRegistryEntry | None:
        """Retrieve a single tool definition by tool_id."""
        stmt = select(ToolRegistryEntry).where(ToolRegistryEntry.tool_id == tool_id)
        return (await self.db.execute(stmt)).scalar_one_or_none()

    async def list_tools(
        self,
        *,
        service: str | None = None,
        category: str | None = None,
        executable: bool | None = None,
        enabled: bool | None = None,
        execution_status: str | None = None,
        execution_mode: str | None = None,
        risk_level: str | None = None,
        search: str | None = None,
        page: int = 1,
        page_size: int = 20,
    ) -> dict[str, Any]:
        """List registered tools with metadata filters and pagination."""
        page = max(1, page)
        page_size = min(100, max(1, page_size))
        offset = (page - 1) * page_size

        stmt = select(ToolRegistryEntry)
        count_stmt = select(func.count(ToolRegistryEntry.id))

        filters = []
        if service:
            filters.append(ToolRegistryEntry.service == service)
        if category:
            filters.append(ToolRegistryEntry.category == category)
        if executable is not None:
            filters.append(ToolRegistryEntry.executable == executable)
        if enabled is not None:
            filters.append(ToolRegistryEntry.enabled == enabled)
        if execution_status:
            filters.append(ToolRegistryEntry.execution_status == execution_status)
        if execution_mode:
            filters.append(ToolRegistryEntry.execution_mode == execution_mode)
        if risk_level:
            filters.append(ToolRegistryEntry.risk_level == risk_level)
        if search:
            pattern = f"%{search}%"
            filters.append(
                or_(
                    ToolRegistryEntry.tool_id.ilike(pattern),
                    ToolRegistryEntry.name.ilike(pattern),
                    ToolRegistryEntry.description.ilike(pattern),
                    ToolRegistryEntry.endpoint.ilike(pattern),
                )
            )

        if filters:
            stmt = stmt.where(*filters)
            count_stmt = count_stmt.where(*filters)

        total = (await self.db.execute(count_stmt)).scalar_one()
        rows = (
            await self.db.execute(
                stmt.order_by(
                    ToolRegistryEntry.executable.desc(),
                    ToolRegistryEntry.service.asc(),
                    ToolRegistryEntry.tool_id.asc(),
                )
                .offset(offset)
                .limit(page_size)
            )
        ).scalars().all()

        return {
            "items": list(rows),
            "total": total,
            "page": page,
            "page_size": page_size,
            "has_more": (offset + len(rows)) < total,
        }

    async def set_enabled(self, tool_id: str, enabled: bool) -> ToolRegistryEntry | None:
        """Enable or disable a registered tool and sync legacy executable flag."""
        entry = await self.get_tool(tool_id)
        if not entry:
            return None
        entry.enabled = enabled
        entry.executable = enabled and entry.execution_status in ("testing", "implemented")
        entry.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return entry

    async def update_lifecycle(
        self, tool_id: str, update: ToolLifecycleUpdateRequest
    ) -> ToolRegistryEntry | None:
        """Promote or change lifecycle state, execution mode, and approval policy."""
        entry = await self.get_tool(tool_id)
        if not entry:
            return None

        entry.execution_status = update.execution_status
        if update.execution_mode is not None:
            entry.execution_mode = update.execution_mode
        elif update.execution_status in ("testing", "implemented") and entry.execution_mode == "none":
            entry.execution_mode = "generic_rest"
            if not entry.handler:
                entry.handler = "generic_rest_executor"
        elif update.execution_status in ("registered", "disabled"):
            if entry.execution_mode == "generic_rest":
                entry.execution_mode = "none"

        if update.handler is not None:
            entry.handler = update.handler
        if update.requires_approval is not None:
            entry.requires_approval = update.requires_approval

        if update.execution_status == "disabled":
            entry.enabled = False
        elif update.execution_status in ("testing", "implemented"):
            entry.enabled = True

        entry.executable = entry.enabled and entry.execution_status in ("testing", "implemented")
        entry.updated_at = datetime.now(timezone.utc)
        await self.db.flush()
        return entry

    async def get_stats(self) -> dict[str, Any]:
        """Return aggregate counts across services, categories, lifecycle, and modes."""
        total = (await self.db.execute(select(func.count(ToolRegistryEntry.id)))).scalar_one()
        executable = (
            await self.db.execute(
                select(func.count(ToolRegistryEntry.id)).where(
                    ToolRegistryEntry.executable.is_(True)
                )
            )
        ).scalar_one()
        enabled = (
            await self.db.execute(
                select(func.count(ToolRegistryEntry.id)).where(
                    ToolRegistryEntry.enabled.is_(True)
                )
            )
        ).scalar_one()

        svc_rows = (
            await self.db.execute(
                select(ToolRegistryEntry.service, func.count(ToolRegistryEntry.id)).group_by(
                    ToolRegistryEntry.service
                )
            )
        ).all()
        cat_rows = (
            await self.db.execute(
                select(ToolRegistryEntry.category, func.count(ToolRegistryEntry.id)).group_by(
                    ToolRegistryEntry.category
                )
            )
        ).all()
        status_rows = (
            await self.db.execute(
                select(ToolRegistryEntry.execution_status, func.count(ToolRegistryEntry.id)).group_by(
                    ToolRegistryEntry.execution_status
                )
            )
        ).all()
        mode_rows = (
            await self.db.execute(
                select(ToolRegistryEntry.execution_mode, func.count(ToolRegistryEntry.id)).group_by(
                    ToolRegistryEntry.execution_mode
                )
            )
        ).all()

        return {
            "total_registered": total,
            "total_executable": executable,
            "total_non_executable": total - executable,
            "total_enabled": enabled,
            "by_service": {row[0]: row[1] for row in svc_rows},
            "by_category": {row[0]: row[1] for row in cat_rows},
            "by_execution_status": {row[0]: row[1] for row in status_rows},
            "by_execution_mode": {row[0]: row[1] for row in mode_rows},
        }
