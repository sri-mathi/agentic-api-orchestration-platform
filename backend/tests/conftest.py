"""Pytest configuration and shared async engine cleanup."""

import pytest_asyncio

from app.database.connection import async_engine


@pytest_asyncio.fixture(autouse=True)
async def _dispose_async_engine():
    """Dispose asyncpg pool after each test so connections do not cross event loops."""
    yield
    await async_engine.dispose()

