"""FastAPI application entrypoint and health endpoints."""

from contextlib import asynccontextmanager

import redis.asyncio as aioredis
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.analytics import router as analytics_router
from app.api.chat import router as chat_router
from app.api.discovery import router as discovery_router
from app.api.documents import router as documents_router
from app.api.evaluation import router as evaluation_router
from app.api.paypal_webhooks import router as webhooks_router
from app.api.system_search import router as system_search_router
from app.api.tools import router as tools_router
from app.config import get_settings
from app.database.connection import async_engine, check_db_health

settings = get_settings()


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage startup and shutdown resources."""
    app.state.redis = aioredis.from_url(
        settings.REDIS_URL,
        encoding="utf-8",
        decode_responses=True,
    )
    yield
    await app.state.redis.aclose()
    await async_engine.dispose()


app = FastAPI(
    title=settings.APP_NAME,
    version="1.0.0",
    description=(
        "Scalable hierarchical agentic platform for 100-1000+ enterprise API tool "
        "definitions, demonstrated through PayPal, with independent RAG and System Search."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(webhooks_router)
app.include_router(tools_router)
app.include_router(discovery_router)
app.include_router(chat_router)
app.include_router(documents_router)
app.include_router(system_search_router)
app.include_router(evaluation_router)
app.include_router(analytics_router)


async def check_redis_health() -> dict[str, str | bool]:
    """Verify Redis connectivity."""
    try:
        pong = await app.state.redis.ping()
        return {"healthy": bool(pong), "status": "connected" if pong else "no_pong"}
    except Exception as exc:
        return {"healthy": False, "status": f"error: {type(exc).__name__}"}


@app.get("/health", tags=["health"])
async def health() -> dict:
    """Liveness and dependency health summary."""
    db_status = await check_db_health()
    redis_status = await check_redis_health()
    overall = db_status["healthy"] and redis_status["healthy"]
    return {
        "status": "healthy" if overall else "degraded",
        "service": settings.APP_NAME,
        "environment": settings.APP_ENV,
        "paypal_env": settings.PAYPAL_ENV,
        "dependencies": {
            "postgresql": db_status,
            "redis": redis_status,
        },
    }


@app.get("/health/live", tags=["health"])
async def liveness() -> dict[str, str]:
    """Kubernetes liveness probe."""
    return {"status": "alive"}


@app.get("/health/ready", tags=["health"])
async def readiness() -> dict:
    """Kubernetes readiness probe."""
    db_status = await check_db_health()
    redis_status = await check_redis_health()
    ready = db_status["healthy"] and redis_status["healthy"]
    return {
        "ready": ready,
        "postgresql": db_status,
        "redis": redis_status,
    }

