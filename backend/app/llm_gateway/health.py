"""Bifrost gateway health check."""

import httpx

from app.config import get_settings


async def check_bifrost_health() -> dict[str, str | bool]:
    """Check whether Bifrost LLM Gateway is reachable."""
    settings = get_settings()
    base = settings.BIFROST_BASE_URL.rstrip("/")
    health_url = base.removesuffix("/v1") + "/health"
    try:
        async with httpx.AsyncClient(timeout=2.0) as client:
            resp = await client.get(health_url)
        return {"healthy": resp.status_code < 500, "status": f"http_{resp.status_code}"}
    except Exception as exc:
        return {"healthy": False, "status": f"unreachable: {type(exc).__name__}"}

