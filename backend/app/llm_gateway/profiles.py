"""Explicit model profiles for fast classification, planning, and RAG."""

from dataclasses import dataclass

from app.config import get_settings


@dataclass(frozen=True)
class ModelProfile:
    """Configuration for a logical LLM task profile routed through Bifrost."""

    name: str
    model: str
    fallback_model: str
    temperature: float
    max_tokens: int


def get_model_profile(profile_name: str) -> ModelProfile:
    """Resolve a logical profile ('fast', 'planner', 'rag') from Settings."""
    settings = get_settings()
    if profile_name == "fast":
        return ModelProfile(
            name="fast",
            model=settings.LLM_FAST_MODEL,
            fallback_model=settings.LLM_FALLBACK_MODEL,
            temperature=0.0,
            max_tokens=512,
        )
    if profile_name == "rag":
        return ModelProfile(
            name="rag",
            model=settings.LLM_RAG_MODEL,
            fallback_model=settings.LLM_FALLBACK_MODEL,
            temperature=0.1,
            max_tokens=1024,
        )
    return ModelProfile(
        name="planner",
        model=settings.LLM_PLANNER_MODEL,
        fallback_model=settings.LLM_FALLBACK_MODEL,
        temperature=0.0,
        max_tokens=1024,
    )

