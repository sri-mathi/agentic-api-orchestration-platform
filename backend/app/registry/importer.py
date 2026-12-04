"""Universal OpenAPI 3.x importer supporting multiple services and auth schemes."""

import json
import re
from pathlib import Path
from typing import Any

from app.registry.models import ToolDefinitionCreate

# Explicit mapping for custom Python adapters (PayPal specialized business logic).
# Only endpoints listed here use custom_adapter; others default to registered (non-executable)
# until promoted to testing/implemented with generic_rest or custom_adapter.
IMPLEMENTED_HANDLERS: dict[tuple[str, str, str], dict[str, Any]] = {
    ("paypal", "POST", "/v2/invoicing/invoices"): {
        "tool_id": "paypal_create_invoice",
        "handler": "paypal_invoice_adapter",
        "risk_level": "high",
        "requires_approval": True,
        "permissions": ["invoice:create"],
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_id": {"type": "string", "description": "Customer external_ref or ID"},
                "amount": {"type": "number", "description": "Invoice amount"},
                "currency": {"type": "string", "description": "ISO currency code (default USD)"},
                "note": {"type": "string", "description": "Optional invoice note"},
                "send": {"type": "boolean", "description": "Send immediately (default true)"},
            },
            "required": ["customer_id", "amount"],
        },
    },
    ("paypal", "GET", "/v2/invoicing/invoices"): {
        "tool_id": "paypal_list_invoices",
        "handler": "paypal_invoice_adapter",
        "risk_level": "low",
        "requires_approval": False,
        "permissions": ["invoice:read"],
    },
    ("paypal", "GET", "/v2/invoicing/invoices/{invoice_id}"): {
        "tool_id": "paypal_get_invoice",
        "handler": "paypal_invoice_adapter",
        "risk_level": "low",
        "requires_approval": False,
        "permissions": ["invoice:read"],
    },
    ("paypal", "GET", "/v1/customer/disputes"): {
        "tool_id": "paypal_list_disputes",
        "handler": "paypal_dispute_adapter",
        "risk_level": "low",
        "requires_approval": False,
        "permissions": ["dispute:read"],
        "input_schema": {
            "type": "object",
            "properties": {
                "customer_ref": {"type": "string", "description": "Customer reference e.g. user_123 or customer_123"},
                "status": {"type": "string", "description": "Dispute status filter e.g. OPEN, RESOLVED, UNDER_REVIEW"},
                "page": {"type": "integer", "description": "Page number"},
                "page_size": {"type": "integer", "description": "Items per page"},
            },
        },
    },
    ("paypal", "GET", "/v1/customer/disputes/{id}"): {
        "tool_id": "paypal_get_dispute",
        "handler": "paypal_dispute_adapter",
        "risk_level": "low",
        "requires_approval": False,
        "permissions": ["dispute:read"],
    },
    ("paypal", "GET", "/v1/reporting/transactions"): {
        "tool_id": "paypal_list_transactions",
        "handler": "paypal_transaction_adapter",
        "risk_level": "low",
        "requires_approval": False,
        "permissions": ["transaction:read"],
    },
    ("paypal", "POST", "/v2/payments/captures/{capture_id}/refund"): {
        "tool_id": "paypal_refund_payment",
        "handler": "paypal_payment_adapter",
        "risk_level": "high",
        "requires_approval": True,
        "permissions": ["payment:refund"],
    },
}

INTERNAL_PLATFORM_TOOLS: list[ToolDefinitionCreate] = [
    ToolDefinitionCreate(
        tool_id="analytics_total_sales",
        name="Calculate Total Sales Volume and Monthly Revenue",
        description=(
            "Calculates completed gross sales volume, monthly revenue, and transaction count "
            "grouped by currency (USD, EUR, GBP) for last month, previous month, or last 30 days "
            "using deterministic parameterized PostgreSQL SQL before refunds."
        ),
        service="analytics",
        category="analytics",
        operation_id="analytics.total_sales",
        http_method="POST",
        endpoint="/internal/analytics/total-sales",
        input_schema={
            "type": "object",
            "properties": {
                "start_date": {"type": "string", "description": "ISO start date (YYYY-MM-DD)"},
                "end_date": {"type": "string", "description": "ISO end date (YYYY-MM-DD)"},
                "currency": {"type": "string", "description": "Optional ISO currency filter"},
            },
        },
        output_schema={"type": "object", "properties": {"totals_by_currency": {"type": "array"}}},
        parameter_metadata={"path": [], "query": [], "header": [], "has_body": True},
        auth_type="internal",
        execution_mode="internal",
        execution_status="implemented",
        risk_level="low",
        requires_approval=False,
        required_permissions=["analytics:read"],
        handler="financial_analytics_adapter",
        version="1.0",
        enabled=True,
        executable=True,
    ),
    ToolDefinitionCreate(
        tool_id="rag_query_docs",
        name="Query PayPal & Platform Documentation (RAG)",
        description=(
            "Answers documentation, guide, and lifecycle questions (PayPal invoice lifecycle, "
            "invoice statuses DRAFT SENT PAID, webhooks emitted, idempotency, dispute resolution "
            "lifecycle, refunds, and dynamic tool discovery architecture) using hybrid BM25 + "
            "vector retrieval and cross-encoder reranking with grounded citations."
        ),
        service="rag",
        category="documentation",
        operation_id="rag.query_docs",
        http_method="POST",
        endpoint="/internal/rag/query",
        input_schema={
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
        output_schema={"type": "object", "properties": {"answer": {"type": "string"}, "citations": {"type": "array"}}},
        parameter_metadata={"path": [], "query": [], "header": [], "has_body": True},
        auth_type="internal",
        execution_mode="internal",
        execution_status="implemented",
        risk_level="low",
        requires_approval=False,
        required_permissions=["rag:read"],
        handler="rag_pipeline_adapter",
        version="1.0",
        enabled=True,
        executable=True,
    ),
    ToolDefinitionCreate(
        tool_id="system_search_tools",
        name="Search Registered Platform Tools",
        description=(
            "Searches the canonical Tool Registry by keyword, category, service, or executable "
            "status to discover available capabilities and permission requirements."
        ),
        service="system_search",
        category="introspection",
        operation_id="system_search.tools",
        http_method="GET",
        endpoint="/internal/system-search/tools",
        input_schema={
            "type": "object",
            "properties": {
                "query": {"type": "string"},
                "category": {"type": "string"},
                "executable_only": {"type": "boolean"},
            },
        },
        output_schema={"type": "object", "properties": {"tools": {"type": "array"}}},
        parameter_metadata={"path": [], "query": ["query", "category", "executable_only"], "header": [], "has_body": False},
        auth_type="internal",
        execution_mode="internal",
        execution_status="implemented",
        risk_level="low",
        requires_approval=False,
        required_permissions=["system:read"],
        handler="system_search_adapter",
        version="1.0",
        enabled=True,
        executable=True,
    ),
    ToolDefinitionCreate(
        tool_id="system_search_executions",
        name="Search Tool Execution History",
        description=(
            "Searches platform tool execution logs by tool_id, status (e.g. FAILED), "
            "correlation_id, or time range with redacted outputs."
        ),
        service="system_search",
        category="audit",
        operation_id="system_search.executions",
        http_method="GET",
        endpoint="/internal/system-search/executions",
        input_schema={
            "type": "object",
            "properties": {
                "tool_id": {"type": "string"},
                "status": {"type": "string"},
                "limit": {"type": "integer"},
            },
        },
        output_schema={"type": "object", "properties": {"executions": {"type": "array"}}},
        parameter_metadata={"path": [], "query": ["tool_id", "status", "limit"], "header": [], "has_body": False},
        auth_type="internal",
        execution_mode="internal",
        execution_status="implemented",
        risk_level="low",
        requires_approval=False,
        required_permissions=["audit:read"],
        handler="system_search_adapter",
        version="1.0",
        enabled=True,
        executable=True,
    ),
]


def _slugify(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")


def _infer_category(spec_name: str, tags: list[str] | None = None) -> str:
    if tags:
        return _slugify(tags[0])[:64]
    stem = spec_name.replace(".json", "")
    parts = stem.split("_")
    return parts[1] if len(parts) > 1 else parts[0]


def _infer_risk(method: str, path: str) -> tuple[str, bool]:
    """Infer risk_level and requires_approval from HTTP method and endpoint path."""
    method_u = method.upper()
    path_l = path.lower()
    sensitive_keywords = ("refund", "payout", "capture", "cancel", "invoice", "void", "transfer")
    if method_u == "GET":
        return "low", False
    if method_u == "DELETE" or any(k in path_l for k in sensitive_keywords):
        return "high", True
    return "medium", False


def _infer_auth_type(components: dict[str, Any]) -> str:
    """Detect authentication scheme from OpenAPI components.securitySchemes."""
    schemes = components.get("securitySchemes", {})
    if not isinstance(schemes, dict) or not schemes:
        return "oauth2"
    for scheme in schemes.values():
        if not isinstance(scheme, dict):
            continue
        stype = scheme.get("type", "").lower()
        if stype == "oauth2":
            return "oauth2"
        if stype == "http" and scheme.get("scheme", "").lower() == "bearer":
            return "bearer"
        if stype == "apikey":
            return "api_key"
    return "oauth2"


def _resolve_schema(schema: Any, components: dict[str, Any], depth: int = 0) -> dict[str, Any]:
    """Shallow-resolve OpenAPI $ref schemas safely without infinite recursion."""
    if not isinstance(schema, dict) or depth > 3:
        return {}
    if "$ref" in schema:
        ref = schema["$ref"]
        if isinstance(ref, str) and ref.startswith("#/components/schemas/"):
            name = ref.split("/")[-1]
            target = components.get("schemas", {}).get(name, {})
            return _resolve_schema(target, components, depth + 1)
        return {"ref": ref}

    resolved: dict[str, Any] = {}
    for key in ("type", "description", "required", "enum", "format"):
        if key in schema:
            resolved[key] = schema[key]
    if "properties" in schema and isinstance(schema["properties"], dict):
        resolved["properties"] = {
            k: _resolve_schema(v, components, depth + 1)
            for k, v in list(schema["properties"].items())[:25]
        }
    if "items" in schema:
        resolved["items"] = _resolve_schema(schema["items"], components, depth + 1)
    return resolved


def parse_openapi_dict(
    data: dict[str, Any],
    *,
    service_name: str = "paypal",
    source_name: str = "openapi.json",
) -> tuple[list[ToolDefinitionCreate], dict[str, Any]]:
    """Parse an OpenAPI 3.x dict for any service with duplicate and error reporting."""
    info = data.get("info", {})
    version = str(info.get("version", "1.0"))[:32]
    components = data.get("components", {})
    paths = data.get("paths", {})
    auth_type = _infer_auth_type(components)

    tools: list[ToolDefinitionCreate] = []
    seen_ops: set[tuple[str, str]] = set()
    seen_ids: set[str] = set()
    duplicates: list[str] = []
    errors: list[str] = []

    if not isinstance(paths, dict):
        return [], {"source": source_name, "errors": ["Invalid 'paths' object in OpenAPI spec"], "duplicates": []}

    for path, path_item in paths.items():
        if not isinstance(path_item, dict):
            errors.append(f"Skipped invalid path item: {path}")
            continue
        path_params = path_item.get("parameters", [])
        for method in ("get", "post", "put", "patch", "delete"):
            if method not in path_item:
                continue
            op = path_item[method]
            if not isinstance(op, dict):
                errors.append(f"Skipped invalid operation {method.upper()} {path}")
                continue

            method_u = method.upper()
            op_key = (method_u, path)
            if op_key in seen_ops:
                duplicates.append(f"{method_u} {path}")
                continue
            seen_ops.add(op_key)

            impl = IMPLEMENTED_HANDLERS.get((service_name, method_u, path))
            op_id = op.get("operationId") or f"{method}_{path}"
            tool_id = impl["tool_id"] if impl else f"{service_name}_{_slugify(op_id)}"[:120]
            if tool_id in seen_ids:
                tool_id = f"{tool_id[:110]}_{len(seen_ids)}"
            seen_ids.add(tool_id)

            summary = str(op.get("summary") or op_id).strip()[:255]
            description = str(op.get("description") or summary).strip()
            tags = op.get("tags") or []
            category = _infer_category(source_name, tags)

            properties: dict[str, Any] = {}
            required_fields: list[str] = []
            path_param_names: list[str] = []
            query_param_names: list[str] = []
            header_param_names: list[str] = []

            for p in path_params + op.get("parameters", []):
                if isinstance(p, dict) and p.get("name"):
                    p_name = str(p["name"])
                    p_in = str(p.get("in", "query")).lower()
                    p_schema = _resolve_schema(p.get("schema", {}), components)
                    properties[p_name] = {
                        "type": p_schema.get("type", "string"),
                        "in": p_in,
                        "description": str(p.get("description", ""))[:300],
                    }
                    if p.get("required") or p_in == "path":
                        required_fields.append(p_name)
                    if p_in == "path":
                        path_param_names.append(p_name)
                    elif p_in == "header":
                        header_param_names.append(p_name)
                    else:
                        query_param_names.append(p_name)

            has_body = False
            req_body = op.get("requestBody", {})
            if isinstance(req_body, dict) and req_body:
                content = req_body.get("content", {})
                json_schema = content.get("application/json", {}).get("schema")
                if json_schema:
                    has_body = True
                    body_resolved = _resolve_schema(json_schema, components)
                    if "properties" in body_resolved:
                        properties.update(body_resolved["properties"])
                        for req_f in body_resolved.get("required", []):
                            if req_f not in required_fields:
                                required_fields.append(req_f)
                    else:
                        properties["body"] = body_resolved

            if impl and "input_schema" in impl:
                input_schema = impl["input_schema"]
            else:
                input_schema = {
                    "type": "object",
                    "properties": properties,
                    "required": required_fields,
                }
            parameter_metadata = {
                "path": path_param_names,
                "query": query_param_names,
                "header": header_param_names,
                "has_body": has_body,
            }

            output_schema: dict[str, Any] = {}
            responses = op.get("responses", {})
            for code in ("200", "201", "202"):
                if code in responses and isinstance(responses[code], dict):
                    resp_schema = (
                        responses[code]
                        .get("content", {})
                        .get("application/json", {})
                        .get("schema")
                    )
                    if resp_schema:
                        output_schema = _resolve_schema(resp_schema, components)
                    break

            inferred_risk, inferred_approval = _infer_risk(method_u, path)
            risk_level = impl["risk_level"] if impl else inferred_risk
            requires_approval = impl["requires_approval"] if impl else inferred_approval
            permissions = impl["permissions"] if impl else [f"{service_name}:{category}:{method.lower()}"]

            tools.append(
                ToolDefinitionCreate(
                    tool_id=tool_id,
                    name=summary,
                    description=description,
                    service=service_name,
                    category=category,
                    operation_id=str(op.get("operationId"))[:128] if op.get("operationId") else None,
                    http_method=method_u,
                    endpoint=path,
                    input_schema=input_schema,
                    output_schema=output_schema,
                    parameter_metadata=parameter_metadata,
                    auth_type=auth_type,
                    execution_mode="custom_adapter" if impl else "none",
                    execution_status="implemented" if impl else "registered",
                    risk_level=risk_level,  # type: ignore[arg-type]
                    requires_approval=requires_approval,
                    required_permissions=permissions,
                    handler=impl["handler"] if impl else None,
                    version=version,
                    enabled=True,
                    executable=bool(impl),
                    metadata_extra={"spec_file": source_name, "operation_id": op.get("operationId")},
                )
            )

    return tools, {"source": source_name, "duplicates": duplicates, "errors": errors}


def parse_openapi_spec(spec_path: Path, service_name: str = "paypal") -> list[ToolDefinitionCreate]:
    """Parse an OpenAPI 3.x JSON file into ToolDefinitionCreate items."""
    data = json.loads(spec_path.read_text(encoding="utf-8"))
    tools, _ = parse_openapi_dict(data, service_name=service_name, source_name=spec_path.name)
    return tools


def load_all_paypal_specs(specs_dir: Path) -> list[ToolDefinitionCreate]:
    """Load all PayPal OpenAPI JSON files in specs_dir plus internal platform tools."""
    all_tools: list[ToolDefinitionCreate] = []
    seen_tool_ids: set[str] = set()

    for tool in INTERNAL_PLATFORM_TOOLS:
        all_tools.append(tool)
        seen_tool_ids.add(tool.tool_id)

    for spec_file in sorted(specs_dir.glob("*.json")):
        parsed = parse_openapi_spec(spec_file, service_name="paypal")
        for tool in parsed:
            if tool.tool_id in seen_tool_ids:
                tool.tool_id = f"{tool.tool_id[:105]}_{_slugify(spec_file.stem)[:15]}"
            seen_tool_ids.add(tool.tool_id)
            all_tools.append(tool)

    return all_tools
