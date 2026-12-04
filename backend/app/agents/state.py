"""Typed LangGraph workflow state definition."""

from typing import Any, TypedDict


class AgentState(TypedDict, total=False):
    """Typed state passed across all LangGraph orchestration nodes."""

    user_query: str
    conversation_id: str
    tenant_id: str
    user_id: str
    permissions: list[str]
    approved: bool

    intent: str
    selected_capability: str
    candidate_tools: list[dict[str, Any]]
    selected_tools: list[dict[str, Any]]
    selected_tool_id: str | None
    tool_arguments: dict[str, Any]

    validation_errors: list[str]
    approval_status: str
    execution_results: dict[str, Any] | None
    trace_id: str
    response: str

    needs_clarification: bool
    discovery_meta: dict[str, Any]
    model_metadata: dict[str, Any]
    latency_breakdown: dict[str, int]

