"""Dynamic Tool Discovery node for LangGraph."""

import time
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.state import AgentState
from app.registry.discovery import get_discovery_service


async def discover_and_rerank(state: AgentState, db: AsyncSession) -> dict[str, Any]:
    """Retrieve only top-K relevant tools (never exposing the entire registry)."""
    start = time.perf_counter()
    discovery = get_discovery_service()
    capability = state.get("selected_capability")
    category_hint = (state.get("discovery_meta") or {}).get("category_hint")

    service_filter = capability if capability in ("paypal", "analytics", "rag", "system_search") else None
    result = await discovery.discover(
        db,
        state["user_query"],
        tenant_id=state.get("tenant_id", "default"),
        permissions=state.get("permissions"),
        service=service_filter,
        category=category_hint,
        executable_only=False,
        confidence_threshold=0.05,
    )

    latency = dict(state.get("latency_breakdown") or {})
    latency["discovery_ms"] = int((time.perf_counter() - start) * 1000)

    return {
        "candidate_tools": result["reranked_candidates"],
        "selected_tools": result["selected_tools"],
        "needs_clarification": result["needs_clarification"],
        "discovery_meta": {
            "category_hint": category_hint,
            "total_indexed": result["total_indexed"],
            "filtered_pool_size": result["filtered_pool_size"],
            "broadened": result["broadened"],
            "top_candidate_non_executable": result["top_candidate_non_executable"],
        },
        "latency_breakdown": latency,
    }

