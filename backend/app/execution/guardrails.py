"""Deterministic pre-execution security, lifecycle, RBAC, and approval guardrails."""

from uuid import uuid4

from pydantic import BaseModel, Field

from app.database.models import ToolRegistryEntry
from app.execution.validator import (
    validate_arguments_against_schema,
    validate_endpoint_path,
    validate_http_method,
)


class GuardrailError(Exception):
    """Base structured error raised by deterministic execution guardrails."""

    def __init__(self, message: str, code: str, status_code: int = 400, details: list[str] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or []


class ExecutionBlockedError(GuardrailError):
    """Raised when tool is disabled, unregistered, or blocked by lifecycle policy."""

    def __init__(self, message: str, code: str = "EXECUTION_BLOCKED") -> None:
        super().__init__(message, code=code, status_code=403)


class PermissionDeniedError(GuardrailError):
    """Raised when user/tenant fails RBAC or tenant isolation checks."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="PERMISSION_DENIED", status_code=403)


class ApprovalRequiredError(GuardrailError):
    """Raised when a sensitive write operation requires explicit human approval."""

    def __init__(self, tool_id: str, risk_level: str) -> None:
        super().__init__(
            f"Tool '{tool_id}' (risk={risk_level}) requires explicit human approval before execution.",
            code="APPROVAL_REQUIRED",
            status_code=202,
        )


class ValidationFailedError(GuardrailError):
    """Raised when method, endpoint, or argument schema validation fails."""

    def __init__(self, message: str, details: list[str]) -> None:
        super().__init__(message, code="VALIDATION_FAILED", status_code=422, details=details)


class UserContext(BaseModel):
    """Caller identity, tenant, permissions, and approval state."""

    user_id: str = "system_user"
    tenant_id: str = "default"
    permissions: list[str] = Field(default_factory=list)
    environment: str = "development"
    approved: bool = False
    correlation_id: str = Field(default_factory=lambda: str(uuid4()))
    conversation_id: str | None = None
    idempotency_key: str | None = None


def enforce_pre_execution_guardrails(
    tool: ToolRegistryEntry | None,
    arguments: dict,
    user_context: UserContext,
) -> None:
    """Run all 10 deterministic pre-execution security and validation checks."""
    # 1. Confirm tool exists
    if not tool:
        raise ExecutionBlockedError("Tool does not exist in registry", code="TOOL_NOT_FOUND")

    # 2. Confirm tool is enabled
    if not tool.enabled:
        raise ExecutionBlockedError(
            f"Tool '{tool.tool_id}' is disabled and cannot be executed",
            code="TOOL_DISABLED",
        )

    # 3. Check lifecycle status
    if tool.execution_status in ("registered", "disabled"):
        raise ExecutionBlockedError(
            f"Tool '{tool.tool_id}' has lifecycle '{tool.execution_status}' and is not executable",
            code="TOOL_NOT_EXECUTABLE",
        )
    if tool.execution_status == "testing" and user_context.environment == "production":
        raise ExecutionBlockedError(
            f"Tool '{tool.tool_id}' is in 'testing' state and blocked in production",
            code="TESTING_TOOL_IN_PROD",
        )
    if tool.execution_mode == "none":
        raise ExecutionBlockedError(
            f"Tool '{tool.tool_id}' has execution_mode='none'",
            code="NO_EXECUTION_MODE",
        )

    # 4. Tenant isolation check
    if tool.tenant_scope not in ("global", user_context.tenant_id):
        raise PermissionDeniedError(
            f"Tenant '{user_context.tenant_id}' cannot access tool scoped to '{tool.tenant_scope}'"
        )

    # 5. RBAC user permission check
    if "*" not in user_context.permissions:
        missing = [p for p in (tool.required_permissions or []) if p not in user_context.permissions]
        if missing:
            raise PermissionDeniedError(
                f"User '{user_context.user_id}' lacks required permissions: {missing}"
            )

    # 6. Verify HTTP method & endpoint path
    method_err = validate_http_method(tool.http_method)
    if method_err:
        raise ValidationFailedError("Invalid HTTP method", [method_err])

    allow_internal = tool.execution_mode == "internal"
    path_err = validate_endpoint_path(tool.endpoint, allow_internal=allow_internal)
    if path_err:
        raise ValidationFailedError("Invalid endpoint path", [path_err])

    # 7. Validate arguments against input_schema
    arg_errors = validate_arguments_against_schema(arguments, tool.input_schema or {})
    if arg_errors:
        raise ValidationFailedError("Argument validation failed", arg_errors)

    # 8 & 9. Risk level & human approval gate
    if (tool.requires_approval or tool.risk_level == "high") and not user_context.approved:
        raise ApprovalRequiredError(tool.tool_id, tool.risk_level)

