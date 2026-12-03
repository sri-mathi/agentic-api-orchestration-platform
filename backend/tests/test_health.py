"""Phase 1 health and infrastructure tests."""

import pytest
from httpx import ASGITransport, AsyncClient

from app.main import app


@pytest.mark.asyncio
async def test_liveness_endpoint() -> None:
    """Verify /health/live returns alive status."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "alive"}


@pytest.mark.asyncio
async def test_health_and_readiness_endpoints() -> None:
    """Verify /health and /health/ready report PostgreSQL and Redis connectivity."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            health_resp = await client.get("/health")
            ready_resp = await client.get("/health/ready")

    assert health_resp.status_code == 200
    health_data = health_resp.json()
    assert health_data["status"] == "healthy"
    assert health_data["dependencies"]["postgresql"]["healthy"] is True
    assert health_data["dependencies"]["redis"]["healthy"] is True

    assert ready_resp.status_code == 200
    ready_data = ready_resp.json()
    assert ready_data["ready"] is True

