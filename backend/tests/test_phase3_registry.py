"""Phase 3 tests: Tool Registry importer, filtering, pagination, and executable separation."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_tool_registry_stats_and_executable_distinction() -> None:
    """Verify 100+ genuine PayPal definitions are registered and executable coverage is tracked."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            stats_resp = await client.get("/api/tools/stats")
            assert stats_resp.status_code == 200
            stats = stats_resp.json()
            assert stats["total_registered"] >= 100
            assert stats["total_executable"] == 11
            assert stats["total_non_executable"] == stats["total_registered"] - 11
            assert stats["by_service"]["paypal"] >= 100


@pytest.mark.asyncio
async def test_tool_registry_filtering_pagination_and_toggle() -> None:
    """Verify /api/tools filtering, pagination, single-tool lookup, and enable/disable."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Executable filter
            exec_resp = await client.get("/api/tools", params={"executable": "true", "page_size": 20})
            assert exec_resp.status_code == 200
            exec_data = exec_resp.json()
            assert exec_data["total"] == 11
            assert all(item["executable"] is True and item["handler"] for item in exec_data["items"])

            # 2. Non-executable filter (genuine PayPal definitions without handlers)
            non_exec_resp = await client.get("/api/tools", params={"executable": "false", "page_size": 10})
            assert non_exec_resp.status_code == 200
            non_exec = non_exec_resp.json()
            assert len(non_exec["items"]) == 10
            assert non_exec["has_more"] is True
            assert all(item["executable"] is False and item["handler"] is None for item in non_exec["items"])

            # 3. Single tool details
            inv_resp = await client.get("/api/tools/paypal_create_invoice")
            assert inv_resp.status_code == 200
            inv = inv_resp.json()
            assert inv["http_method"] == "POST"
            assert inv["endpoint"] == "/v2/invoicing/invoices"
            assert inv["risk_level"] == "high"
            assert "invoice:create" in inv["required_permissions"]

            # 4. Toggle enable/disable and restore
            disable_resp = await client.patch(
                "/api/tools/paypal_create_invoice/status", json={"enabled": False}
            )
            assert disable_resp.status_code == 200
            assert disable_resp.json()["enabled"] is False

            enable_resp = await client.patch(
                "/api/tools/paypal_create_invoice/status", json={"enabled": True}
            )
            assert enable_resp.status_code == 200
            assert enable_resp.json()["enabled"] is True

