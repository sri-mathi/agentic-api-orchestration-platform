"""Phase 5 tests: Bifrost LLM Gateway + LangGraph orchestration workflows."""

import json

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.agents.graph import AgentOrchestrator
from app.database.connection import AsyncSessionLocal
from app.llm_gateway.bifrost_client import BifrostClient
from app.main import app


@pytest.mark.asyncio
async def test_bifrost_client_routing_and_fallback() -> None:
    """Verify BifrostClient routes through gateway and falls back when primary model fails."""
    called_models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        called_models.append(body["model"])
        if len(called_models) == 1:
            return httpx.Response(429, json={"error": "rate limit"})
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [{"message": {"content": '{"intent": "LIST_DISPUTES", "capability": "paypal"}'}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "total_tokens": 20},
            },
        )

    client = BifrostClient(transport=httpx.MockTransport(handler))
    res = await client.complete_json(
        profile_name="fast",
        messages=[{"role": "user", "content": "Show open disputes for user_123"}],
        trace_id="trace-bifrost-test",
    )
    assert len(called_models) == 2
    assert res["fallback_used"] is True
    assert res["parsed"]["intent"] == "LIST_DISPUTES"
    assert res["usage"]["total_tokens"] == 20


@pytest.mark.asyncio
async def test_langgraph_with_mocked_bifrost_disputes_and_analytics() -> None:
    """Verify LangGraph + Bifrost end-to-end for disputes and total sales analytics."""
    def bifrost_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        sys_msg = body["messages"][0]["content"]
        user_msg = body["messages"][1]["content"]

        if "Classify the user request" in sys_msg:
            if "dispute" in user_msg.lower():
                content = '{"intent": "LIST_DISPUTES", "capability": "paypal", "category_hint": "disputes"}'
            else:
                content = '{"intent": "ANALYTICS_SALES", "capability": "analytics", "category_hint": "analytics"}'
        elif "Select the single best tool_id" in sys_msg:
            if "dispute" in user_msg.lower():
                content = '{"tool_id": "paypal_list_disputes", "arguments": {"customer_ref": "user_123", "status": "OPEN"}}'
            else:
                content = '{"tool_id": "analytics_total_sales", "arguments": {}}'
        else:
            content = "Verified summary from Bifrost."

        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [{"message": {"content": content}}],
                "usage": {"total_tokens": 25},
            },
        )

    orchestrator = AgentOrchestrator(bifrost=BifrostClient(transport=httpx.MockTransport(bifrost_handler)))
    async with AsyncSessionLocal() as db:
        # 1. Open disputes for user_123
        dispute_state = await orchestrator.run(
            db,
            {
                "user_query": "Find open disputes associated with customer user_123",
                "conversation_id": "conv-dispute-1",
                "tenant_id": "default",
                "user_id": "user_123",
                "permissions": ["dispute:read"],
                "approved": False,
                "trace_id": "trace-d1",
            },
        )
        assert dispute_state["intent"] == "LIST_DISPUTES"
        assert dispute_state["selected_tool_id"] == "paypal_list_disputes"
        assert len(dispute_state["selected_tools"]) <= 7
        assert dispute_state["execution_results"]["status"] == "SUCCESS"
        assert dispute_state["execution_results"]["result"]["total"] >= 1
        assert dispute_state["model_metadata"]["classifier"]["via"] == "bifrost"

        # 2. Total sales volume analytics
        sales_state = await orchestrator.run(
            db,
            {
                "user_query": "Calculate total sales volume for the previous month",
                "conversation_id": "conv-sales-1",
                "tenant_id": "default",
                "user_id": "user_123",
                "permissions": ["analytics:read"],
                "approved": False,
                "trace_id": "trace-s1",
            },
        )
        assert sales_state["selected_tool_id"] == "analytics_total_sales"
        assert sales_state["execution_results"]["status"] == "SUCCESS"
        assert len(sales_state["execution_results"]["result"]["totals_by_currency"]) >= 1


@pytest.mark.asyncio
async def test_chat_api_invoice_approval_and_execution() -> None:
    """Verify /api/chat enforces human approval on invoice creation then executes when approved."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Unapproved high-risk invoice creation -> pending approval
            resp1 = await client.post(
                "/api/chat",
                json={
                    "user_query": "Create and send an invoice for $50 to customer_123",
                    "conversation_id": "conv-inv-approval-test",
                    "approved": False,
                },
            )
            assert resp1.status_code == 200
            data1 = resp1.json()
            assert data1["selected_tool_id"] == "paypal_create_invoice"
            assert data1["approval_status"] == "pending"
            assert data1["execution_results"] is None

            # 2. Approved -> executes MockPayPalProvider.create_invoice
            resp2 = await client.post(
                "/api/chat",
                json={
                    "user_query": "Create and send an invoice for $50 to customer_123",
                    "conversation_id": "conv-inv-approval-test",
                    "approved": True,
                },
            )
            assert resp2.status_code == 200
            data2 = resp2.json()
            assert data2["approval_status"] == "approved"
            assert data2["execution_results"]["status"] == "SUCCESS"
            assert data2["execution_results"]["result"]["amount"] == "50.00"
            assert data2["execution_results"]["result"]["status"] == "SENT"

