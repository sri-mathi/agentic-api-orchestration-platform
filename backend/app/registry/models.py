"""Pydantic schemas for the Universal Tool Registry."""

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

ExecutionStatus = Literal["registered", "testing", "implemented", "disabled"]
ExecutionMode = Literal["generic_rest", "custom_adapter", "internal", "none"]


class ToolDefinitionCreate(BaseModel):
    """Schema for registering or updating a tool definition."""

    tool_id: str = Field(..., min_length=2, max_length=128)
    name: str = Field(..., min_length=2, max_length=255)
    description: str = Field(..., min_length=2)
    service: str = Field(default="paypal", max_length=64)
    category: str = Field(default="general", max_length=64)
    operation_id: str | None = Field(default=None, max_length=128)
    http_method: str = Field(default="GET", max_length=16)
    endpoint: str = Field(..., max_length=512)
    input_schema: dict[str, Any] = Field(default_factory=dict)
    output_schema: dict[str, Any] = Field(default_factory=dict)
    parameter_metadata: dict[str, Any] = Field(default_factory=dict)
    auth_type: str = Field(default="oauth2", max_length=64)
    execution_mode: ExecutionMode = "none"
    execution_status: ExecutionStatus = "registered"
    risk_level: Literal["low", "medium", "high"] = "low"
    requires_approval: bool = False
    required_permissions: list[str] = Field(default_factory=list)
    handler: str | None = None
    version: str = "1.0"
    enabled: bool = True
    executable: bool = False
    tenant_scope: str = "global"
    timeout_seconds: int = Field(default=20, ge=1, le=120)
    retry_config: dict[str, Any] = Field(
        default_factory=lambda: {"max_retries": 2, "backoff_base": 1.0}
    )
    metadata_extra: dict[str, Any] | None = None


class ToolDefinitionResponse(BaseModel):
    """Public representation of a registered tool definition."""

    id: str
    tool_id: str
    name: str
    description: str
    service: str
    category: str
    operation_id: str | None
    http_method: str
    endpoint: str
    input_schema: dict[str, Any]
    output_schema: dict[str, Any]
    parameter_metadata: dict[str, Any]
    auth_type: str
    execution_mode: str
    execution_status: str
    risk_level: str
    requires_approval: bool
    required_permissions: list[str]
    handler: str | None
    version: str
    enabled: bool
    executable: bool
    tenant_scope: str
    timeout_seconds: int
    retry_config: dict[str, Any]
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ToolListResponse(BaseModel):
    """Paginated tool list response."""

    items: list[ToolDefinitionResponse]
    total: int
    page: int
    page_size: int
    has_more: bool


class ToolStatsResponse(BaseModel):
    """Summary counts distinguishing lifecycle states and execution modes."""

    total_registered: int
    total_executable: int
    total_non_executable: int
    total_enabled: int
    by_service: dict[str, int]
    by_category: dict[str, int]
    by_execution_status: dict[str, int]
    by_execution_mode: dict[str, int]


class ToolToggleRequest(BaseModel):
    """Request body to enable or disable a tool."""

    enabled: bool


class ToolLifecycleUpdateRequest(BaseModel):
    """Request body to promote, test, or disable a registered tool."""

    execution_status: ExecutionStatus
    execution_mode: ExecutionMode | None = None
    requires_approval: bool | None = None
    handler: str | None = None


class ToolTestRequest(BaseModel):
    """Request body to test an executable or testing-state tool."""

    arguments: dict[str, Any] = Field(default_factory=dict)
    approved: bool = False
    tenant_id: str = "default"
    user_id: str = "admin_tester"
    permissions: list[str] = Field(default_factory=lambda: ["*"])
