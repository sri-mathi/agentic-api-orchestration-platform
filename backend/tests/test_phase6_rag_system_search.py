"""Phase 6 tests: Independent RAG Pipeline and System Search with access controls."""

import json

import httpx
import pytest
from httpx import ASGITransport, AsyncClient

from app.llm_gateway.bifrost_client import BifrostClient
from app.main import app
from app.rag.ingestion import RagDocumentStore
from app.rag.pipeline import RagPipelineService


@pytest.mark.asyncio
async def test_rag_pipeline_grounded_answer_and_access_control() -> None:
    """Verify RAG hybrid retrieval, grounded Bifrost answer, citations, and document access control."""
    def bifrost_rag_handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content.decode("utf-8"))
        return httpx.Response(
            200,
            json={
                "model": body["model"],
                "choices": [
                    {
                        "message": {
                            "content": (
                                "According to paypal_invoicing_lifecycle.md, invoices transition "
                                "from DRAFT to SENT, SCHEDULED, PARTIALLY_PAID, and PAID "
                                "(emitting INVOICING.INVOICE.PAID)."
                            )
                        }
                    }
                ],
                "usage": {"total_tokens": 60},
            },
        )

    store = RagDocumentStore()
    store.ingest_directory()
    store.ingest_text(
        doc_id="secret_internal_runbook",
        title="Internal Ops Runbook",
        content="Internal rotation procedure: rotate vault keys every 30 days.",
        source_file="internal_runbook.md",
        access_scope="admin_only",
        rebuild_index=True,
    )

    rag = RagPipelineService(store=store, bifrost=BifrostClient(transport=httpx.MockTransport(bifrost_rag_handler)))

    # 1. Public PayPal invoice lifecycle question
    res = await rag.query("Explain the PayPal invoice lifecycle", permissions=["rag:read"], top_k=3)
    assert "DRAFT" in res["answer"] or "SENT" in res["answer"]
    assert len(res["citations"]) >= 1
    assert any(c["source_file"] == "paypal_invoicing_lifecycle.md" for c in res["citations"])

    # 2. Document-level access control: standard user cannot retrieve admin_only doc
    std_res = await rag.query("Internal rotation procedure vault keys", permissions=["rag:read"], top_k=3)
    assert all(c["doc_id"] != "secret_internal_runbook" for c in std_res["citations"])

    # 3. Admin user can retrieve admin_only doc
    adm_res = await rag.query("Internal rotation procedure vault keys", permissions=["rag:admin"], top_k=3)
    assert any(c["doc_id"] == "secret_internal_runbook" for c in adm_res["citations"])


@pytest.mark.asyncio
async def test_documents_and_system_search_apis() -> None:
    """Verify /api/documents and /api/system-search endpoints including RBAC enforcement."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Documents list & query
            docs_resp = await client.get("/api/documents")
            assert docs_resp.status_code == 200
            assert docs_resp.json()["total_documents"] >= 3

            q_resp = await client.post(
                "/api/documents/query",
                json={"query": "Explain PayPal invoice lifecycle", "top_k": 3},
            )
            assert q_resp.status_code == 200
            assert len(q_resp.json()["citations"]) >= 1

            # 2. System Search: find tools for refunds
            tools_resp = await client.get("/api/system-search/tools", params={"query": "refund"})
            assert tools_resp.status_code == 200
            tools_data = tools_resp.json()
            assert tools_data["count"] >= 1
            assert any("refund" in t["tool_id"] for t in tools_data["items"])

            # 3. System Search RBAC: missing system:read -> 403
            denied_resp = await client.get(
                "/api/system-search/tools", headers={"X-Permissions": "invoice:read"}
            )
            assert denied_resp.status_code == 403

            # 4. System Search failed executions
            failed_resp = await client.get("/api/system-search/executions/failed")
            assert failed_resp.status_code == 200
            assert "items" in failed_resp.json()

            # 5. End-to-end /api/chat routing to RAG & System Search
            chat_rag = await client.post(
                "/api/chat",
                json={"user_query": "Explain the PayPal invoice lifecycle using documentation"},
            )
            assert chat_rag.status_code == 200
            assert chat_rag.json()["selected_tool_id"] == "rag_query_docs"
            assert len(chat_rag.json()["execution_results"]["result"]["citations"]) >= 1

            chat_sys = await client.post(
                "/api/chat",
                json={"user_query": "Search execution history for failed PayPal operations"},
            )
            assert chat_sys.status_code == 200
            assert chat_sys.json()["selected_tool_id"] == "system_search_executions"

