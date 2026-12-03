"""Metadata-driven Generic REST API executor for any configured ServiceProvider."""

import asyncio
import re
from typing import Any
from urllib.parse import quote

from app.database.models import ToolRegistryEntry
from app.execution.guardrails import ValidationFailedError
from app.providers.base import ProviderError, ProviderRateLimitError
from app.providers.service_registry import ServiceProviderRegistry, get_service_provider_registry

PATH_PLACEHOLDER_RE = re.compile(r"\{([a-zA-Z0-9_]+)\}")


class GenericRestExecutor:
    """Executes OpenAPI-registered REST operations via configured ServiceProviders."""

    def __init__(self, provider_registry: ServiceProviderRegistry | None = None) -> None:
        self.provider_registry = provider_registry or get_service_provider_registry()

    def _build_request_parts(
        self, tool: ToolRegistryEntry, arguments: dict[str, Any], idempotency_key: str | None
    ) -> tuple[str, dict[str, Any], dict[str, str], dict[str, Any] | None]:
        """Split flat arguments into path, query, header, and JSON body parts."""
        param_meta = tool.parameter_metadata or {}
        path_names = set(param_meta.get("path") or [])
        query_names = set(param_meta.get("query") or [])
        header_names = set(param_meta.get("header") or [])

        # Also detect {placeholder} tokens directly from endpoint template
        placeholders = set(PATH_PLACEHOLDER_RE.findall(tool.endpoint))
        path_names |= placeholders

        resolved_path = tool.endpoint
        for pname in placeholders:
            if pname not in arguments or arguments[pname] is None:
                raise ValidationFailedError(
                    "Missing path parameter", [f"Missing required path parameter '{pname}'"]
                )
            encoded_val = quote(str(arguments[pname]), safe="")
            resolved_path = resolved_path.replace(f"{{{pname}}}", encoded_val)

        query_params: dict[str, Any] = {}
        headers: dict[str, str] = {}
        body_payload: dict[str, Any] = {}

        for key, val in arguments.items():
            if val is None or key in path_names:
                continue
            if key in query_names:
                query_params[key] = val
            elif key in header_names:
                headers[key] = str(val)
            else:
                if tool.http_method.upper() == "GET":
                    query_params[key] = val
                else:
                    body_payload[key] = val

        if idempotency_key and tool.http_method.upper() in ("POST", "PUT", "PATCH"):
            if tool.service == "paypal":
                headers["PayPal-Request-Id"] = idempotency_key
            else:
                headers["Idempotency-Key"] = idempotency_key

        json_body = body_payload if (body_payload and tool.http_method.upper() != "GET") else None
        return resolved_path, query_params, headers, json_body

    async def execute(
        self,
        tool: ToolRegistryEntry,
        arguments: dict[str, Any],
        *,
        idempotency_key: str | None = None,
    ) -> tuple[dict[str, Any], int]:
        """Execute a generic_rest tool with bounded retries and Retry-After handling."""
        provider = self.provider_registry.get(tool.service)
        path, query_params, headers, json_body = self._build_request_parts(
            tool, arguments, idempotency_key
        )

        retry_cfg = tool.retry_config or {}
        max_retries = min(3, max(0, int(retry_cfg.get("max_retries", 2))))
        backoff_base = float(retry_cfg.get("backoff_base", 1.0))

        attempt = 0
        while True:
            try:
                result = await provider.execute_request(
                    method=tool.http_method,
                    path=path,
                    params=query_params or None,
                    json_body=json_body,
                    headers=headers or None,
                    timeout_seconds=tool.timeout_seconds or 20,
                )
                return result, attempt
            except ProviderRateLimitError as exc:
                if attempt >= max_retries:
                    raise
                attempt += 1
                await asyncio.sleep(min(5.0, float(exc.retry_after)))
            except ProviderError as exc:
                if not exc.retryable or attempt >= max_retries:
                    raise
                attempt += 1
                await asyncio.sleep(min(5.0, backoff_base * (2 ** (attempt - 1))))

