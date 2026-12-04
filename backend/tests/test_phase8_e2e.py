"""Phase 8 end-to-end tests: PayPal Data Explorer APIs, Analytics, and full platform flow."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_paypal_data_explorer_and_analytics_endpoints() -> None:
    """Verify all /api/paypal-data/* and /api/analytics/sales-summary endpoints."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            for entity, min_total in [
                ("customers", 500),
                ("invoices", 1000),
                ("transactions", 10000),
                ("disputes", 100),
                ("refunds", 200),
            ]:
                resp = await client.get(f"/api/paypal-data/{entity}", params={"page_size": 5})
                assert resp.status_code == 200
                data = resp.json()
                assert data["total"] >= min_total
                assert len(data["items"]) == 5
                assert all(
                    item["data_source"] in ("SYNTHETIC", "PAYPAL_SANDBOX")
                    for item in data["items"]
                )

            sales_resp = await client.get("/api/analytics/sales-summary", params={"days": 30})
            assert sales_resp.status_code == 200
            sales_data = sales_resp.json()
            assert sales_data["metric"] == "completed_gross_sales_before_refunds"
            assert len(sales_data["totals_by_currency"]) >= 1

