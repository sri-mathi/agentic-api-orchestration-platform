"""Centralized Bifrost LLM Gateway client (all model calls route here)."""

import json
import time
from typing import Any

import httpx
import structlog

from app.config import get_settings
from app.llm_gateway.profiles import get_model_profile

logger = structlog.get_logger(__name__)


class BifrostGatewayError(Exception):
    """Raised when both primary and fallback Bifrost model calls fail."""


class BifrostClient:
    """OpenAI-compatible client routing every LLM request through Bifrost Gateway."""

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self.settings = get_settings()
        self.base_url = self.settings.BIFROST_BASE_URL.rstrip("/")
        self._transport = transport

    async def _call_chat_completions(
        self,
        *,
        model: str,
        messages: list[dict[str, str]],
        temperature: float,
        max_tokens: int,
        tools: list[dict[str, Any]] | None = None,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        headers = {
            "Authorization": f"Bearer {self.settings.BIFROST_API_KEY}",
            "Content-Type": "application/json",
        }
        if trace_id:
            headers["X-Correlation-Id"] = trace_id

        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if tools:
            payload["tools"] = tools
            payload["tool_choice"] = "auto"

        async with httpx.AsyncClient(
            timeout=float(self.settings.BIFROST_TIMEOUT_SECONDS),
            transport=self._transport,
        ) as client:
            resp = await client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
        if resp.status_code >= 400:
            raise BifrostGatewayError(
                f"Bifrost returned HTTP {resp.status_code} for model '{model}'"
            )
        return resp.json()

    async def complete(
        self,
        *,
        profile_name: str,
        messages: list[dict[str, str]],
        tools: list[dict[str, Any]] | None = None,
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        """Execute an LLM call via Bifrost with automatic fallback to LLM_FALLBACK_MODEL."""
        profile = get_model_profile(profile_name)
        start = time.perf_counter()
        models_to_try = [profile.model]
        if profile.fallback_model and profile.fallback_model != profile.model:
            models_to_try.append(profile.fallback_model)

        last_err: Exception | None = None
        for idx, model_name in enumerate(models_to_try):
            try:
                raw = await self._call_chat_completions(
                    model=model_name,
                    messages=messages,
                    temperature=profile.temperature,
                    max_tokens=profile.max_tokens,
                    tools=tools,
                    trace_id=trace_id,
                )
                latency_ms = int((time.perf_counter() - start) * 1000)
                choice = (raw.get("choices") or [{}])[0]
                message = choice.get("message") or {}
                usage = raw.get("usage") or {}
                return {
                    "content": message.get("content") or "",
                    "tool_calls": message.get("tool_calls") or [],
                    "model_used": raw.get("model") or model_name,
                    "profile": profile.name,
                    "fallback_used": idx > 0,
                    "usage": usage,
                    "latency_ms": latency_ms,
                }
            except Exception as exc:
                last_err = exc
                logger.warning(
                    "bifrost_model_failed",
                    profile=profile.name,
                    model=model_name,
                    attempt=idx + 1,
                    error=str(exc),
                )

        raise BifrostGatewayError(f"All Bifrost models failed: {last_err}")

    async def complete_json(
        self,
        *,
        profile_name: str,
        messages: list[dict[str, str]],
        trace_id: str | None = None,
    ) -> dict[str, Any]:
        """Request JSON-structured output through Bifrost and parse safely."""
        res = await self.complete(
            profile_name=profile_name,
            messages=messages,
            trace_id=trace_id,
        )
        content = res["content"].strip()
        if content.startswith("```"):
            content = content.strip("`").removeprefix("json").strip()
        parsed = json.loads(content)
        return {**res, "parsed": parsed}

