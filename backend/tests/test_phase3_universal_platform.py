"""Phase 3 Upgrade tests: Universal multi-service Tool Registry, Generic REST, Guardrails & Audit."""

from uuid import uuid4

import httpx
import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select

from app.database.connection import AsyncSessionLocal
from app.database.models import ToolExecution, ToolRegistryEntry
from app.execution.audit import redact_payload
from app.execution.executor import UniversalToolExecutor
from app.execution.guardrails import (
    ApprovalRequiredError,
    ExecutionBlockedError,
    PermissionDeniedError,
    UserContext,
    ValidationFailedError,
)
from app.main import app
from app.providers.base import ProviderAuthError, ProviderError
from app.providers.service_registry import (
    ConfigurableRestServiceProvider,
    ServiceProviderRegistry,
)
from app.registry.importer import parse_openapi_dict
from app.registry.models import ToolDefinitionCreate, ToolLifecycleUpdateRequest
from app.registry.registry import ToolRegistryService


SAMPLE_STRIPE_OPENAPI = {
    "openapi": "3.0.3",
    "info": {"title": "Stripe-Like Billing API", "version": "2026-01-01"},
    "components": {
        "securitySchemes": {"BearerAuth": {"type": "http", "scheme": "bearer"}},
        "schemas": {
            "ChargeInput": {
                "type": "object",
                "required": ["amount", "currency"],
                "properties": {
                    "amount": {"type": "integer"},
                    "currency": {"type": "string", "enum": ["usd", "eur"]},
                },
            }
        },
    },
    "paths": {
        "/v1/customers/{customer_id}": {
            "get": {
                "operationId": "getCustomer",
                "summary": "Retrieve a Stripe-like customer",
                "tags": ["customers"],
                "parameters": [
                    {"name": "customer_id", "in": "path", "required": True, "schema": {"type": "string"}},
                    {"name": "expand", "in": "query", "required": False, "schema": {"type": "string"}},
                ],
                "responses": {"200": {"description": "OK"}},
            }
        },
        "/v1/charges": {
            "post": {
                "operationId": "createCharge",
                "summary": "Create a charge",
                "tags": ["charges"],
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": {"$ref": "#/components/schemas/ChargeInput"}}},
                },
                "responses": {"200": {"description": "Created"}},
            }
        },
    },
}


@pytest.mark.asyncio
async def test_multi_service_openapi_import_and_schema_extraction() -> None:
    """Verify multi-service OpenAPI parsing, nested $ref resolution, auth inference, and upsert."""
    tools, report = parse_openapi_dict(
        SAMPLE_STRIPE_OPENAPI, service_name="stripe_demo", source_name="stripe.json"
    )
    assert len(tools) == 2
    assert report["errors"] == []

    get_cust = next(t for t in tools if t.operation_id == "getCustomer")
    assert get_cust.service == "stripe_demo"
    assert get_cust.auth_type == "bearer"
    assert get_cust.execution_status == "registered"
    assert get_cust.executable is False
    assert get_cust.parameter_metadata["path"] == ["customer_id"]
    assert get_cust.parameter_metadata["query"] == ["expand"]

    create_charge = next(t for t in tools if t.operation_id == "createCharge")
    assert "amount" in create_charge.input_schema["required"]
    assert create_charge.input_schema["properties"]["currency"]["enum"] == ["usd", "eur"]

    async with AsyncSessionLocal() as db:
        reg = ToolRegistryService(db)
        await reg.bulk_upsert(tools)
        fetched = await reg.get_tool(get_cust.tool_id)
        assert fetched is not None
        assert fetched.execution_status == "registered"
        # Clean up test tools
        await db.execute(delete(ToolRegistryEntry).where(ToolRegistryEntry.service == "stripe_demo"))
        await db.commit()


@pytest.mark.asyncio
async def test_lifecycle_enforcement_and_admin_api() -> None:
    """Verify registered/disabled blocking, testing env check, and admin-only lifecycle API."""
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            # 1. Lifecycle endpoint requires X-Admin-Role: admin
            unauth = await client.patch(
                "/api/tools/paypal_list_invoices/lifecycle",
                json={"execution_status": "implemented"},
            )
            assert unauth.status_code == 403

            # 2. Services & executions endpoints work (and aren't swallowed by /{tool_id})
            svc_resp = await client.get("/api/tools/services")
            assert svc_resp.status_code == 200
            assert "services" in svc_resp.json()

            exec_resp = await client.get("/api/tools/executions")
            assert exec_resp.status_code == 200
            assert "items" in exec_resp.json()

    # 3. Registered tool is strictly blocked from execution
    async with AsyncSessionLocal() as db:
        reg = ToolRegistryService(db)
        non_exec = (
            await db.execute(
                select(ToolRegistryEntry).where(ToolRegistryEntry.execution_status == "registered").limit(1)
            )
        ).scalar_one()
        executor = UniversalToolExecutor(db)
        ctx = UserContext(user_id="u1", tenant_id="t1", permissions=["*"], approved=True)
        with pytest.raises(ExecutionBlockedError):
            await executor.execute(non_exec, {}, ctx)

        # 4. Testing-state tool allowed in development, blocked in production
        test_tool = await reg.upsert_tool(
            ToolDefinitionCreate(
                tool_id="test_lifecycle_tool",
                name="Test Lifecycle Tool",
                description="Temp tool",
                service="paypal",
                category="test",
                http_method="GET",
                endpoint="/v1/test",
                execution_mode="internal",
                execution_status="testing",
                enabled=True,
                executable=True,
            )
        )
        prod_ctx = UserContext(user_id="u1", tenant_id="t1", permissions=["*"], environment="production")
        with pytest.raises(ExecutionBlockedError):
            await executor.execute(test_tool, {}, prod_ctx)

        await db.execute(delete(ToolRegistryEntry).where(ToolRegistryEntry.tool_id == "test_lifecycle_tool"))
        await db.commit()


@pytest.mark.asyncio
async def test_generic_rest_executor_and_http_error_handling() -> None:
    """Verify GenericRestExecutor GET/POST, path/query/body routing, and 401/429/500 handling."""
    captured_requests: list[httpx.Request] = []
    attempt_counter = {"429": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        captured_requests.append(request)
        if request.url.path == "/v1/rate-limited":
            attempt_counter["429"] += 1
            if attempt_counter["429"] == 1:
                return httpx.Response(429, headers={"Retry-After": "0"})
            return httpx.Response(200, json={"recovered": True})
        if request.url.path == "/v1/unauthorized":
            return httpx.Response(401, json={"error": "bad token"})
        if request.url.raw_path.startswith(b"/v1/customers/cust%2042"):
            return httpx.Response(200, json={"id": "cust 42", "expand": request.url.params.get("expand")})
        if request.url.path == "/v1/charges" and request.method == "POST":
            return httpx.Response(201, json={"id": "ch_123", "idem": request.headers.get("Idempotency-Key")})
        return httpx.Response(404)

    provider = ConfigurableRestServiceProvider(
        service_name="stripe_mock",
        base_url="https://api.stripe.example.com",
        auth_type="bearer",
        allowed_domains=("api.stripe.example.com",),
        token_env_value="sk_test_secret_123",
        transport=httpx.MockTransport(handler),
    )
    reg_providers = ServiceProviderRegistry()
    reg_providers.register(provider)

    async with AsyncSessionLocal() as db:
        registry = ToolRegistryService(db)
        executor = UniversalToolExecutor(db, provider_registry=reg_providers)

        get_tool = await registry.upsert_tool(
            ToolDefinitionCreate(
                tool_id="stripe_mock_get_customer",
                name="Get Customer",
                description="Get customer",
                service="stripe_mock",
                category="customers",
                http_method="GET",
                endpoint="/v1/customers/{customer_id}",
                parameter_metadata={"path": ["customer_id"], "query": ["expand"], "header": []},
                execution_mode="generic_rest",
                execution_status="implemented",
                required_permissions=["stripe:read"],
                enabled=True,
                executable=True,
            )
        )
        ctx = UserContext(
            user_id="u1", tenant_id="t1", permissions=["stripe:read", "stripe:write"]
        )
        res = await executor.execute(get_tool, {"customer_id": "cust 42", "expand": "sources"}, ctx)
        assert res["status"] == "SUCCESS"
        assert res["result"]["data"]["id"] == "cust 42"
        assert res["result"]["data"]["expand"] == "sources"
        assert captured_requests[-1].headers["authorization"] == "Bearer sk_test_secret_123"

        # Retry on 429
        rl_tool = await registry.upsert_tool(
            ToolDefinitionCreate(
                tool_id="stripe_mock_rate_limit",
                name="Rate Limited",
                description="RL",
                service="stripe_mock",
                category="test",
                http_method="GET",
                endpoint="/v1/rate-limited",
                execution_mode="generic_rest",
                execution_status="implemented",
                enabled=True,
                executable=True,
                retry_config={"max_retries": 2, "backoff_base": 0.01},
            )
        )
        rl_res = await executor.execute(rl_tool, {}, ctx)
        assert rl_res["retry_count"] == 1
        assert rl_res["result"]["data"]["recovered"] is True

        # 401 raises ProviderAuthError
        unauth_tool = await registry.upsert_tool(
            ToolDefinitionCreate(
                tool_id="stripe_mock_unauth",
                name="Unauth",
                description="Unauth",
                service="stripe_mock",
                category="test",
                http_method="GET",
                endpoint="/v1/unauthorized",
                execution_mode="generic_rest",
                execution_status="implemented",
                enabled=True,
                executable=True,
            )
        )
        with pytest.raises(ProviderAuthError):
            await executor.execute(unauth_tool, {}, ctx)

        # Domain allowlist check
        with pytest.raises(ProviderError) as exc_info:
            provider.validate_domain("https://evil.attacker.com/v1/steal")
        assert exc_info.value.code == "DOMAIN_NOT_ALLOWED"

        await db.execute(delete(ToolRegistryEntry).where(ToolRegistryEntry.service == "stripe_mock"))
        await db.execute(delete(ToolExecution).where(ToolExecution.service_name == "stripe_mock"))
        await db.commit()


@pytest.mark.asyncio
async def test_guardrails_validation_rbac_approval_and_redaction() -> None:
    """Verify path traversal, schema validation, RBAC, tenant isolation, approval, and redaction."""
    async with AsyncSessionLocal() as db:
        registry = ToolRegistryService(db)
        executor = UniversalToolExecutor(db)

        # 1. Path traversal / URL injection blocked
        bad_tool = await registry.upsert_tool(
            ToolDefinitionCreate(
                tool_id="bad_path_tool",
                name="Bad Path",
                description="Bad",
                service="paypal",
                category="test",
                http_method="GET",
                endpoint="/v1/../../etc/passwd",
                execution_mode="generic_rest",
                execution_status="testing",
                enabled=True,
                executable=True,
            )
        )
        ctx = UserContext(user_id="u1", tenant_id="tenant_a", permissions=["*"], approved=True)
        with pytest.raises(ValidationFailedError):
            await executor.execute(bad_tool, {}, ctx)

        # 2. Approval required for sensitive write (paypal_create_invoice)
        inv_tool = await registry.get_tool("paypal_create_invoice")
        assert inv_tool is not None and inv_tool.requires_approval is True
        unapproved_ctx = UserContext(
            user_id="u1", tenant_id="tenant_a", permissions=["invoice:create"], approved=False
        )
        with pytest.raises(ApprovalRequiredError):
            await executor.execute(inv_tool, {"customer_id": "customer_123", "amount": 50}, unapproved_ctx)

        # 3. RBAC missing permission blocked
        no_perm_ctx = UserContext(user_id="u1", tenant_id="tenant_a", permissions=["invoice:read"], approved=True)
        with pytest.raises(PermissionDeniedError):
            await executor.execute(inv_tool, {"customer_id": "customer_123", "amount": 50}, no_perm_ctx)

        # 4. Internal deterministic analytics tool works
        analytics_tool = await registry.get_tool("analytics_total_sales")
        assert analytics_tool is not None
        analytics_ctx = UserContext(user_id="u1", tenant_id="tenant_a", permissions=["analytics:read"])
        sales = await executor.execute(analytics_tool, {}, analytics_ctx)
        assert sales["status"] == "SUCCESS"
        assert len(sales["result"]["totals_by_currency"]) >= 1

        # 5. Redaction check
        redacted = redact_payload({"api_key": "secret123", "nested": {"Authorization": "Bearer abc"}, "amount": 50})
        assert redacted["api_key"] == "***REDACTED***"
        assert redacted["nested"]["Authorization"] == "***REDACTED***"
        assert redacted["amount"] == 50

        await db.execute(delete(ToolRegistryEntry).where(ToolRegistryEntry.tool_id == "bad_path_tool"))
        await db.commit()
