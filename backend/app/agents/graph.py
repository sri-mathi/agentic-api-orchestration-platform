"""LangGraph StateGraph orchestrating intent, discovery, validation, approval, and execution."""

import json
import time
from typing import Any
from uuid import uuid4

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.planner import plan_execution
from app.agents.router import discover_and_rerank
from app.agents.state import AgentState
from app.agents.supervisor import understand_and_classify
from app.execution.executor import UniversalToolExecutor
from app.execution.guardrails import (
    ApprovalRequiredError,
    GuardrailError,
    UserContext,
    enforce_pre_execution_guardrails,
)
from app.execution.validator import validate_arguments_against_schema
from app.llm_gateway.bifrost_client import BifrostClient
from app.observability.langfuse import get_observability_tracker
from app.registry.registry import ToolRegistryService


class AgentOrchestrator:
    """Compiles and runs the LangGraph workflow with checkpointing and Bifrost."""

    def __init__(self, bifrost: BifrostClient | None = None) -> None:
        self.bifrost = bifrost or BifrostClient()
        self.checkpointer = MemorySaver()

    def build_graph(self, db: AsyncSession):
        """Construct the typed LangGraph StateGraph bound to the current DB session."""
        registry = ToolRegistryService(db)
        executor = UniversalToolExecutor(db)

        async def node_classify(state: AgentState) -> dict[str, Any]:
            return await understand_and_classify(state, self.bifrost)

        async def node_discover(state: AgentState) -> dict[str, Any]:
            return await discover_and_rerank(state, db)

        async def node_plan(state: AgentState) -> dict[str, Any]:
            return await plan_execution(state, self.bifrost)

        async def node_validate(state: AgentState) -> dict[str, Any]:
            tool_id = state.get("selected_tool_id")
            if not tool_id:
                return {"validation_errors": ["No tool selected for execution"]}
            tool = await registry.get_tool(tool_id)
            if not tool:
                return {"validation_errors": [f"Tool '{tool_id}' not found in registry"]}
            if not tool.executable or tool.execution_status in ("registered", "disabled"):
                return {
                    "validation_errors": [
                        f"Capability '{tool.tool_id}' is registered in the catalog ({tool.execution_status}) "
                        "but is not yet enabled for execution."
                    ]
                }
            errs = validate_arguments_against_schema(
                state.get("tool_arguments") or {}, tool.input_schema or {}
            )
            return {"validation_errors": errs}

        async def node_permission_risk(state: AgentState) -> dict[str, Any]:
            tool = await registry.get_tool(state["selected_tool_id"])  # type: ignore[index]
            ctx = UserContext(
                user_id=state.get("user_id", "default_user"),
                tenant_id=state.get("tenant_id", "default"),
                permissions=state.get("permissions") or [],
                approved=bool(state.get("approved", False)),
                correlation_id=state.get("trace_id", str(uuid4())),
                conversation_id=state.get("conversation_id"),
            )
            try:
                enforce_pre_execution_guardrails(tool, state.get("tool_arguments") or {}, ctx)
                return {"approval_status": "approved" if ctx.approved else "not_required"}
            except ApprovalRequiredError:
                return {"approval_status": "pending"}
            except GuardrailError as exc:
                return {"approval_status": "denied", "validation_errors": [exc.message]}

        async def node_human_approval(state: AgentState) -> dict[str, Any]:
            return {
                "approval_status": "pending",
                "response": (
                    f"Approval required before executing '{state.get('selected_tool_id')}' "
                    f"with arguments {json.dumps(state.get('tool_arguments') or {})}. "
                    "Awaiting explicit human approval before executing."
                ),
            }

        async def node_execute(state: AgentState) -> dict[str, Any]:
            start = time.perf_counter()
            tool = await registry.get_tool(state["selected_tool_id"])  # type: ignore[index]
            ctx = UserContext(
                user_id=state.get("user_id", "default_user"),
                tenant_id=state.get("tenant_id", "default"),
                permissions=state.get("permissions") or [],
                approved=bool(state.get("approved", False)),
                correlation_id=state.get("trace_id", str(uuid4())),
                conversation_id=state.get("conversation_id"),
            )
            result = await executor.execute(tool, state.get("tool_arguments") or {}, ctx)
            latency = dict(state.get("latency_breakdown") or {})
            latency["execution_ms"] = int((time.perf_counter() - start) * 1000)
            return {"execution_results": result, "latency_breakdown": latency}

        async def node_respond(state: AgentState) -> dict[str, Any]:
            if state.get("needs_clarification"):
                return {
                    "response": (
                        "I could not find a high-confidence matching tool for your request. "
                        "Could you please clarify the operation or service you need?"
                    )
                }
            if state.get("validation_errors"):
                return {
                    "response": "Request could not be executed: " + "; ".join(state["validation_errors"])
                }
            if state.get("approval_status") == "pending":
                return {"response": state.get("response", "Human approval required.")}

            exec_res = state.get("execution_results") or {}
            tool_id = state.get("selected_tool_id")
            try:
                llm_res = await self.bifrost.complete(
                    profile_name="fast",
                    messages=[
                        {
                            "role": "system",
                            "content": "Summarize the verified tool execution result concisely and accurately.",
                        },
                        {
                            "role": "user",
                            "content": f"Query: {state['user_query']}\nTool: {tool_id}\nResult: {json.dumps(exec_res)[:2500]}",
                        },
                    ],
                    trace_id=state.get("trace_id"),
                )
                return {"response": llm_res["content"]}
            except Exception:
                return {
                    "response": f"Executed '{tool_id}' successfully: {json.dumps(exec_res.get('result', exec_res))}"
                }

        def route_after_discover(state: AgentState) -> str:
            return "generate_response" if state.get("needs_clarification") else "plan_execution"

        def route_after_validate(state: AgentState) -> str:
            return "generate_response" if state.get("validation_errors") else "permission_risk_check"

        def route_after_permission(state: AgentState) -> str:
            status = state.get("approval_status")
            if status == "pending":
                return "human_approval"
            if status == "denied":
                return "generate_response"
            return "execute_tool"

        graph = StateGraph(AgentState)
        graph.add_node("understand_classify", node_classify)
        graph.add_node("discover_rerank", node_discover)
        graph.add_node("plan_execution", node_plan)
        graph.add_node("validate_arguments", node_validate)
        graph.add_node("permission_risk_check", node_permission_risk)
        graph.add_node("human_approval", node_human_approval)
        graph.add_node("execute_tool", node_execute)
        graph.add_node("generate_response", node_respond)

        graph.add_edge(START, "understand_classify")
        graph.add_edge("understand_classify", "discover_rerank")
        graph.add_conditional_edges("discover_rerank", route_after_discover)
        graph.add_edge("plan_execution", "validate_arguments")
        graph.add_conditional_edges("validate_arguments", route_after_validate)
        graph.add_conditional_edges("permission_risk_check", route_after_permission)
        graph.add_edge("human_approval", "generate_response")
        graph.add_edge("execute_tool", "generate_response")
        graph.add_edge("generate_response", END)

        return graph.compile(checkpointer=self.checkpointer)

    async def run(self, db: AsyncSession, initial_state: AgentState) -> AgentState:
        """Invoke the compiled LangGraph workflow with thread checkpointing and Langfuse trace."""
        start = time.perf_counter()
        compiled = self.build_graph(db)
        config = {"configurable": {"thread_id": initial_state["conversation_id"]}}
        final_state = await compiled.ainvoke(initial_state, config=config)
        total_ms = int((time.perf_counter() - start) * 1000)
        get_observability_tracker().record_agent_trace(dict(final_state), total_ms=total_ms)
        return final_state

