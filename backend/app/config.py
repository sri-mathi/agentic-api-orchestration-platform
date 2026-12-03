"""Application configuration loaded from environment variables."""

from functools import lru_cache
from typing import Literal

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Centralized platform settings."""

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # Application
    APP_NAME: str = "Datazoic Agentic Tool Orchestration Platform"
    APP_ENV: str = "development"
    DEBUG: bool = True
    LOG_LEVEL: str = "INFO"
    SECRET_KEY: str = "dev-secret-key-change-in-production"

    # PostgreSQL
    POSTGRES_HOST: str = "localhost"
    POSTGRES_PORT: int = 5432
    POSTGRES_DB: str = "datazoic_platform"
    POSTGRES_USER: str = "datazoic"
    POSTGRES_PASSWORD: str = "datazoic_dev_password"
    DATABASE_URL: str = (
        "postgresql+asyncpg://datazoic:datazoic_dev_password@localhost:5432/datazoic_platform"
    )
    DATABASE_SYNC_URL: str = (
        "postgresql+psycopg2://datazoic:datazoic_dev_password@localhost:5432/datazoic_platform"
    )

    # Redis & Celery
    REDIS_URL: str = "redis://localhost:6379/0"
    CELERY_BROKER_URL: str = "redis://localhost:6379/1"
    CELERY_RESULT_BACKEND: str = "redis://localhost:6379/2"

    # Vector Store
    VECTOR_STORE_BACKEND: Literal["qdrant", "pgvector", "memory"] = "qdrant"
    QDRANT_HOST: str = "localhost"
    QDRANT_PORT: int = 6333
    QDRANT_API_KEY: str = ""
    QDRANT_TOOL_COLLECTION: str = "tool_definitions"
    QDRANT_RAG_COLLECTION: str = "rag_documents"

    # Bifrost LLM Gateway
    BIFROST_BASE_URL: str = "http://localhost:8080/v1"
    BIFROST_API_KEY: str = "bifrost-local-key"
    BIFROST_TIMEOUT_SECONDS: int = 30
    BIFROST_MAX_RETRIES: int = 2
    LLM_FAST_MODEL: str = "gpt-4o-mini"
    LLM_PLANNER_MODEL: str = "gpt-4o"
    LLM_RAG_MODEL: str = "claude-3-5-sonnet"
    LLM_FALLBACK_MODEL: str = "gemini-2.0-flash"

    # PayPal (Live-money operations are disabled)
    PAYPAL_ENV: Literal["MOCK", "PAYPAL_SANDBOX"] = "MOCK"
    PAYPAL_CLIENT_ID: str = ""
    PAYPAL_CLIENT_SECRET: str = ""
    PAYPAL_BASE_URL: str = "https://api-m.sandbox.paypal.com"
    PAYPAL_WEBHOOK_ID: str = ""

    # Langfuse
    LANGFUSE_ENABLED: bool = False
    LANGFUSE_PUBLIC_KEY: str = ""
    LANGFUSE_SECRET_KEY: str = ""
    LANGFUSE_HOST: str = "https://cloud.langfuse.com"

    # Discovery & RAG
    DISCOVERY_TOP_K: int = 7
    DISCOVERY_CONFIDENCE_THRESHOLD: float = 0.25
    EMBEDDING_MODEL: str = "BAAI/bge-small-en-v1.5"
    RERANKER_MODEL: str = "cross-encoder/ms-marco-MiniLM-L-6-v2"


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()

