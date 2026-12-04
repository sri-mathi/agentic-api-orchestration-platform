"""Phase 7 tests: Langfuse observability traces, 60-query benchmark, and RAGAS metrics."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.database.connection import AsyncSessionLocal
from app.evaluation.benchmark import get_benchmark_runner
from app.evaluation.metrics import ndcg_at_k, precision_at_k, recall_at_k, reciprocal_rank
from app.main import app
from app.observability.langfuse import get_observability_tracker


def test_retrieval_metric_functions() -> None:
    """Verify Recall@K, Precision@K, MRR, and NDCG@K math."""
    retrieved = ["tool_a", "tool_b", "tool_c", "tool_d"]
    expected = {"tool_b"}
    assert recall_at_k(retrieved, expected, 3) == 1.0
    assert precision_at_k(retrieved, expected, 2) == 0.5
    assert reciprocal_rank(retrieved, expected) == 0.5
    assert 0.6 <= ndcg_at_k(retrieved, expected, 3) <= 0.7


@pytest.mark.asyncio
async def test_observability_trace_redaction_and_chat_recording() -> None:
    """Verify Langfuse/observability tracker records redacted traces for /api/chat."""
    tracker = get_observability_tracker()
    rec = tracker.record_agent_trace(
        {
            "trace_id": "trace-redact-1",
            "conversation_id": "conv-1",
            "tenant_id": "default",
            "user_id": "user_123",
            "user_query": "test",
            "intent": "CREATE_INVOICE",
            "selected_capability": "paypal",
            "selected_tool_id": "paypal_create_invoice",
            "tool_arguments": {"api_key": "secret-xyz", "amount": 50},
            "model_metadata": {"fast": {"model": "qwen/qwen3.8-27b", "usage": {"total_tokens": 100}}},
            "latency_breakdown": {"discovery_ms": 12},
            "execution_results": {"status": "SUCCESS"},
        },
        total_ms=50,
    )
    assert rec["arguments_redacted"]["api_key"] == "***REDACTED***"
    assert rec["arguments_redacted"]["amount"] == 50
    assert rec["total_tokens"] == 100
    assert rec["estimated_cost_usd"] > 0


@pytest.mark.asyncio
async def test_benchmark_60_queries_and_evaluation_endpoints() -> None:
    """Run the 60-query benchmark + RAGAS eval and verify /api/evaluation/* endpoints."""
    runner = get_benchmark_runner()
    async with AsyncSessionLocal() as db:
        report = await runner.run(db, top_k=7)

    assert report["total_queries"] >= 60
    assert report["retrieval_metrics"]["recall_at_k"] >= 0.60
    assert report["retrieval_metrics"]["mrr"] >= 0.40
    assert report["retrieval_metrics"]["ndcg_at_k"] >= 0.45
    assert report["baseline_comparison"]["context_token_reduction_pct"] > 80.0
    assert report["rag_metrics"]["cases_evaluated"] >= 9
    assert report["rag_metrics"]["citation_correctness"] >= 0.66
    assert report["rag_metrics"]["ragas_framework_imported"] is True

    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            ov = await client.get("/api/evaluation/overview")
            assert ov.status_code == 200
            assert ov.json()["data_counts"]["transactions"] >= 10000

            hist = await client.get("/api/evaluation/history")
            assert hist.status_code == 200
            assert hist.json()["count"] >= 1

            traces = await client.get("/api/evaluation/traces")
            assert traces.status_code == 200
            assert traces.json()["count"] >= 1

