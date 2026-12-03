"""FastAPI router for Dynamic Tool Discovery & Discovery Visualizer."""

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import get_db
from app.registry.discovery import get_discovery_service

router = APIRouter(prefix="/api/discovery", tags=["discovery"])


class DiscoverySearchRequest(BaseModel):
    """Request payload for dynamic hybrid tool discovery."""

    query: str = Field(..., min_length=1)
    tenant_id: str = "default"
    permissions: list[str] | None = None
    service: str | None = None
    category: str | None = None
    executable_only: bool = False
    risk_levels: list[str] | None = None
    top_k: int | None = Field(default=None, ge=1, le=20)
    confidence_threshold: float | None = Field(default=None, ge=0.0, le=1.0)


@router.post("/search")
async def search_tools(
    body: DiscoverySearchRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Run hybrid BM25 + Vector + Cross-Encoder discovery and return full stage trace."""
    service = get_discovery_service()
    return await service.discover(
        db,
        body.query,
        tenant_id=body.tenant_id,
        permissions=body.permissions,
        service=body.service,
        category=body.category,
        executable_only=body.executable_only,
        risk_levels=body.risk_levels,
        top_k=body.top_k,
        confidence_threshold=body.confidence_threshold,
    )


@router.post("/reindex")
async def reindex_discovery(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Rebuild BM25 and Qdrant vector indexes from PostgreSQL tool_registry."""
    service = get_discovery_service()
    count = await service.rebuild_indexes(db)
    return {"status": "reindexed", "indexed_tools": count}

