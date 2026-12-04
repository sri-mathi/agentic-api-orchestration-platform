"""Dynamic Tool Discovery: metadata filters + BM25 + vector + cross-encoder reranking."""

import time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.database.models import ToolRegistryEntry
from app.retrieval.bm25 import BM25Index
from app.retrieval.reranker import CrossEncoderReranker
from app.retrieval.vector_search import VectorSearchIndex


def _build_search_text(tool: ToolRegistryEntry) -> str:
    """Build rich searchable text from tool name, description, endpoint, and parameters."""
    props = list((tool.input_schema or {}).get("properties", {}).keys())
    params_str = " ".join(props[:20])
    return (
        f"{tool.tool_id} | {tool.name} | {tool.service} {tool.category} | "
        f"{tool.http_method} {tool.endpoint} | {tool.description} | params: {params_str}"
    )


def _tool_to_summary(tool: ToolRegistryEntry) -> dict[str, Any]:
    return {
        "id": tool.id,
        "tool_id": tool.tool_id,
        "name": tool.name,
        "description": tool.description,
        "service": tool.service,
        "category": tool.category,
        "http_method": tool.http_method,
        "endpoint": tool.endpoint,
        "input_schema": tool.input_schema,
        "risk_level": tool.risk_level,
        "requires_approval": tool.requires_approval,
        "required_permissions": tool.required_permissions,
        "execution_mode": tool.execution_mode,
        "execution_status": tool.execution_status,
        "executable": tool.executable,
        "enabled": tool.enabled,
        "search_text": _build_search_text(tool),
    }


class DynamicToolDiscoveryService:
    """Hybrid tool discovery engine that never exposes the full registry to the LLM."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.bm25 = BM25Index()
        self.vector = VectorSearchIndex(collection_name=self.settings.QDRANT_TOOL_COLLECTION)
        self.reranker = CrossEncoderReranker()
        self._indexed_count = 0

    async def rebuild_indexes(self, db: AsyncSession) -> int:
        """Load all enabled tools from PostgreSQL and rebuild BM25 + Vector indexes."""
        rows = (
            await db.execute(select(ToolRegistryEntry).where(ToolRegistryEntry.enabled.is_(True)))
        ).scalars().all()
        docs = [_tool_to_summary(r) for r in rows]
        self.bm25.build(docs, text_key="search_text")
        self.vector.rebuild(docs, text_key="search_text", id_key="tool_id")
        self._indexed_count = len(docs)
        return len(docs)

    async def _ensure_indexed(self, db: AsyncSession) -> None:
        if self._indexed_count == 0:
            await self.rebuild_indexes(db)

    async def _filter_allowed_tools(
        self,
        db: AsyncSession,
        *,
        tenant_id: str,
        permissions: list[str] | None,
        service: str | None,
        category: str | None,
        executable_only: bool,
        risk_levels: list[str] | None,
    ) -> dict[str, ToolRegistryEntry]:
        """Apply PostgreSQL metadata + RBAC filters before retrieval."""
        stmt = select(ToolRegistryEntry).where(
            ToolRegistryEntry.enabled.is_(True),
            ToolRegistryEntry.execution_status != "disabled",
        )
        if service:
            stmt = stmt.where(ToolRegistryEntry.service == service)
        if category:
            stmt = stmt.where(ToolRegistryEntry.category == category)
        if executable_only:
            stmt = stmt.where(ToolRegistryEntry.executable.is_(True))
        if risk_levels:
            stmt = stmt.where(ToolRegistryEntry.risk_level.in_(risk_levels))

        rows = (await db.execute(stmt)).scalars().all()
        allowed: dict[str, ToolRegistryEntry] = {}
        for r in rows:
            if r.tenant_scope not in ("global", tenant_id):
                continue
            if permissions is not None and "*" not in permissions:
                req = r.required_permissions or []
                if any(p not in permissions for p in req):
                    continue
            allowed[r.tool_id] = r
        return allowed

    async def discover(
        self,
        db: AsyncSession,
        query: str,
        *,
        tenant_id: str = "default",
        permissions: list[str] | None = None,
        service: str | None = None,
        category: str | None = None,
        executable_only: bool = False,
        risk_levels: list[str] | None = None,
        top_k: int | None = None,
        confidence_threshold: float | None = None,
    ) -> dict[str, Any]:
        """Run hybrid retrieval (BM25 + Vector -> Merge/Dedup -> Cross-Encoder -> Top-K)."""
        start = time.perf_counter()
        await self._ensure_indexed(db)

        k = top_k or self.settings.DISCOVERY_TOP_K
        threshold = (
            confidence_threshold
            if confidence_threshold is not None
            else self.settings.DISCOVERY_CONFIDENCE_THRESHOLD
        )

        allowed_map = await self._filter_allowed_tools(
            db,
            tenant_id=tenant_id,
            permissions=permissions,
            service=service,
            category=category,
            executable_only=executable_only,
            risk_levels=risk_levels,
        )
        broadened = False
        if not allowed_map and (service or category):
            broadened = True
            allowed_map = await self._filter_allowed_tools(
                db,
                tenant_id=tenant_id,
                permissions=permissions,
                service=None,
                category=None,
                executable_only=executable_only,
                risk_levels=risk_levels,
            )

        allowed_ids = set(allowed_map.keys())
        bm25_hits = self.bm25.search(query, top_k=30, allowed_ids=allowed_ids, id_key="tool_id")
        vector_hits = self.vector.search(query, top_k=30, allowed_ids=allowed_ids)

        # Merge & deduplicate by tool_id using Reciprocal Rank Fusion (RRF) + hybrid score
        merged_by_id: dict[str, dict[str, Any]] = {}
        for rank, item in enumerate(bm25_hits, start=1):
            tid = item["tool_id"]
            merged_by_id[tid] = {
                **item,
                "bm25_score": item.get("bm25_score", 0.0),
                "vector_score": 0.0,
                "bm25_rank": rank,
            }
        for rank, item in enumerate(vector_hits, start=1):
            tid = item["tool_id"]
            if tid in merged_by_id:
                merged_by_id[tid]["vector_score"] = item.get("vector_score", 0.0)
                merged_by_id[tid]["vector_rank"] = rank
            else:
                merged_by_id[tid] = {
                    **item,
                    "bm25_score": 0.0,
                    "vector_score": item.get("vector_score", 0.0),
                    "vector_rank": rank,
                }

        merged_list: list[dict[str, Any]] = []
        max_rrf = 2.0 / 61.0
        for item in merged_by_id.values():
            rrf = 0.0
            if "bm25_rank" in item:
                rrf += 1.0 / (60.0 + item["bm25_rank"])
            if "vector_rank" in item:
                rrf += 1.0 / (60.0 + item["vector_rank"])
            rrf_norm = rrf / max_rrf
            hybrid = (
                0.4 * float(item["bm25_score"])
                + 0.4 * float(item["vector_score"])
                + 0.2 * rrf_norm
            )
            item["hybrid_score"] = round(hybrid, 4)
            merged_list.append(item)
        merged_list.sort(key=lambda x: x["hybrid_score"], reverse=True)

        # Cross-encoder reranking on top 30 merged candidates
        reranked = self.reranker.rerank(query, merged_list[:30], text_key="search_text", top_k=k)

        # Broaden if confidence below threshold and category/service filters were restrictive
        max_score = reranked[0]["rerank_score"] if reranked else 0.0
        if max_score < threshold and (service or category) and not broadened:
            broadened = True
            return await self.discover(
                db,
                query,
                tenant_id=tenant_id,
                permissions=permissions,
                service=None,
                category=None,
                executable_only=executable_only,
                risk_levels=risk_levels,
                top_k=k,
                confidence_threshold=threshold,
            )

        # Filter selected tools by confidence threshold (keep top_k if above threshold)
        selected = [c for c in reranked if c["rerank_score"] >= threshold][:k]
        confidence_passed = len(selected) > 0
        needs_clarification = not confidence_passed
        top_non_executable = bool(selected and not selected[0].get("executable", False))

        # Strip internal search_text from response items
        def _clean(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            return [{key: v for key, v in it.items() if key != "search_text"} for it in items]

        latency_ms = int((time.perf_counter() - start) * 1000)
        return {
            "query": query,
            "total_indexed": self._indexed_count,
            "filtered_pool_size": len(allowed_ids),
            "broadened": broadened,
            "top_k": k,
            "confidence_threshold": threshold,
            "confidence_passed": confidence_passed,
            "needs_clarification": needs_clarification,
            "top_candidate_non_executable": top_non_executable,
            "latency_ms": latency_ms,
            "bm25_candidates": _clean(bm25_hits[:10]),
            "vector_candidates": _clean(vector_hits[:10]),
            "merged_candidates": _clean(merged_list[:15]),
            "reranked_candidates": _clean(reranked),
            "selected_tools": _clean(selected),
        }


_discovery_singleton: DynamicToolDiscoveryService | None = None


def get_discovery_service() -> DynamicToolDiscoveryService:
    """Return singleton DynamicToolDiscoveryService."""
    global _discovery_singleton
    if _discovery_singleton is None:
        _discovery_singleton = DynamicToolDiscoveryService()
    return _discovery_singleton

