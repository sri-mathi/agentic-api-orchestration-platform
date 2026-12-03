"""Phase 4 tests: Dynamic Tool Discovery (BM25 + Vector + Cross-Encoder + Fallback)."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.database.connection import AsyncSessionLocal
from app.main import app
from app.registry.discovery import get_discovery_service


@pytest.mark.asyncio
async def test_hybrid_discovery_and_retrieval_metrics() -> None:
    """Verify hybrid retrieval ranks expected tools in top-K across core scenarios."""
    cases = [
        ("Create and send an invoice for $50 to customer_123", "paypal_create_invoice"),
        ("Calculate total sales volume for the previous month", "analytics_total_sales"),
        ("Find open disputes associated with customer user_123", "paypal_list_disputes"),
        ("Explain the PayPal invoice lifecycle using documentation", "rag_query_docs"),
        ("Search execution history for failed PayPal operations", "system_search_executions"),
    ]
    service = get_discovery_service()
    recalls = []
    mrrs = []

    async with AsyncSessionLocal() as db:
        await service.rebuild_indexes(db)
        for query, expected_tool in cases:
            res = await service.discover(db, query, top_k=7, confidence_threshold=0.05)
            selected_ids = [t["tool_id"] for t in res["selected_tools"]]
            assert len(selected_ids) <= 7
            assert res["total_indexed"] >= 100
            hit = expected_tool in selected_ids
            recalls.append(1.0 if hit else 0.0)
            if hit:
                rank = selected_ids.index(expected_tool) + 1
                mrrs.append(1.0 / rank)
            else:
                mrrs.append(0.0)

    mean_recall = sum(recalls) / len(recalls)
    mean_mrr = sum(mrrs) / len(mrrs)
    assert mean_recall >= 0.8, f"Expected Recall@7 >= 0.8, got {mean_recall}"
    assert mean_mrr >= 0.4, f"Expected MRR >= 0.4, got {mean_mrr}"


@pytest.mark.asyncio
async def test_discovery_confidence_fallback_and_filters() -> None:
    """Verify confidence threshold fallback and executable_only metadata filtering."""
    service = get_discovery_service()
    async with AsyncSessionLocal() as db:
        # 1. Executable-only filter
        exec_res = await service.discover(
            db, "disputes for customer", executable_only=True, top_k=5, confidence_threshold=0.01
        )
        assert all(t["executable"] is True for t in exec_res["selected_tools"])

        # 2. High confidence threshold triggers clarification fallback on unrelated query
        low_res = await service.discover(
            db, "quantum astrophysics telescope calibration", top_k=5, confidence_threshold=0.95
        )
        assert low_res["confidence_passed"] is False
        assert low_res["needs_clarification"] is True
        assert low_res["selected_tools"] == []


@pytest.mark.asyncio
async def test_discovery_api_endpoint() -> None:
    """Verify POST /api/discovery/search returns full stage trace for Discovery Visualizer."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            resp = await client.post(
                "/api/discovery/search",
                json={"query": "open disputes for user_123", "top_k": 5, "confidence_threshold": 0.05},
            )
            assert resp.status_code == 200
            data = resp.json()
            assert "bm25_candidates" in data
            assert "vector_candidates" in data
            assert "merged_candidates" in data
            assert "reranked_candidates" in data
            assert "selected_tools" in data
            assert data["latency_ms"] >= 0

