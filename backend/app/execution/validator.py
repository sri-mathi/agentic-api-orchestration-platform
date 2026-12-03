"""Deterministic validation for HTTP methods, endpoints, and JSON-schema arguments."""

import re
from typing import Any

ALLOWED_HTTP_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE"}


def validate_http_method(method: str) -> str | None:
    """Verify HTTP method is in the strict allowlist."""
    if not method or method.upper() not in ALLOWED_HTTP_METHODS:
        return f"Unsupported HTTP method '{method}'. Allowed: {sorted(ALLOWED_HTTP_METHODS)}"
    return None


def validate_endpoint_path(path: str, *, allow_internal: bool = False) -> str | None:
    """Reject path traversal, embedded schemes/hosts, or malformed paths."""
    if not path or not path.startswith("/"):
        return f"Endpoint path '{path}' must be a relative path starting with '/'"
    lowered = path.lower()
    if ".." in path or "\\" in path or "@" in path or "://" in lowered:
        return f"Endpoint path '{path}' contains forbidden characters or URL injection"
    if re.search(r"\s", path):
        return f"Endpoint path '{path}' must not contain whitespace"
    if not allow_internal and not (path.startswith("/v1/") or path.startswith("/v2/")):
        # Allow standard versioned REST paths or /api/ /customers /charges etc. for multi-service specs
        if any(bad in lowered for bad in ("localhost", "127.0.0.1", "169.254.", "file:")):
            return f"Endpoint path '{path}' references a restricted host"
    return None


def _matches_type(value: Any, expected_type: str) -> bool:
    if expected_type == "string":
        return isinstance(value, str)
    if expected_type == "integer":
        return isinstance(value, int) and not isinstance(value, bool)
    if expected_type == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected_type == "boolean":
        return isinstance(value, bool)
    if expected_type == "array":
        return isinstance(value, list)
    if expected_type == "object":
        return isinstance(value, dict)
    return True


def validate_arguments_against_schema(
    arguments: dict[str, Any], input_schema: dict[str, Any]
) -> list[str]:
    """Validate arguments against OpenAPI-derived input_schema."""
    errors: list[str] = []
    if not isinstance(arguments, dict):
        return ["Arguments must be a JSON object"]

    required_fields = input_schema.get("required") or []
    properties = input_schema.get("properties") or {}

    for req in required_fields:
        if req not in arguments or arguments[req] is None or arguments[req] == "":
            errors.append(f"Missing required parameter: '{req}'")

    for key, value in arguments.items():
        if value is None or key not in properties:
            continue
        prop_schema = properties[key]
        if not isinstance(prop_schema, dict):
            continue
        expected_type = prop_schema.get("type")
        if expected_type and not _matches_type(value, expected_type):
            errors.append(
                f"Parameter '{key}' expected type '{expected_type}', got '{type(value).__name__}'"
            )
        allowed_enum = prop_schema.get("enum")
        if isinstance(allowed_enum, list) and value not in allowed_enum:
            errors.append(f"Parameter '{key}' must be one of {allowed_enum}")

    return errors

