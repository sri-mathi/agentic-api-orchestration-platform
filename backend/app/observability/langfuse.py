"""Langfuse v5 OpenTelemetry observability integration following best practices.

Uses semantic observation types (agent, generation, retriever, guardrail, tool),
propagate_attributes (user_id, session_id, tags, trace_name), and built-in
masking + redact_payload() so secrets/PII never reach Langfuse.
"""

from datetime import datetime, timezone
from typing import Any

import structlog

from app.config import get_settings
from app.execution.audit import redact_payload

logger = structlog.get_logger(__name__)


def _estimate_cost_usd(total_tokens: int, model_name: str) -> float:
    """Approximate per-token cost estimate for observability reporting."""
    if total_tokens <= 0 or model_name in ("none", "heuristic_fallback"):
        return 0.0
    return round((total_tokens / 1_000_000) * 0.20, 6)


class ObservabilityTracker:
    """Records redacted, hierarchical OpenTelemetry traces to Langfuse and a local buffer."""

    def __init__(self, max_traces: int = 200) -> None:
        self.settings = get_settings()
        self._traces: list[dict[str, Any]] = []
        self._max_traces = max_traces
        self._langfuse: Any = None
        if (
            self.settings.LANGFUSE_ENABLED
            and self.settings.LANGFUSE_PUBLIC_KEY
            and self.settings.LANGFUSE_SECRET_KEY
        ):
            try:
                from langfuse import Langfuse

                self._langfuse = Langfuse(
                    public_key=self.settings.LANGFUSE_PUBLIC_KEY,
                    secret_key=self.settings.LANGFUSE_SECRET_KEY,
                    host=self.settings.LANGFUSE_HOST,
                    environment=self.settings.APP_ENV,
                    mask=lambda data: redact_payload(data),
                )
            except Exception as exc:
                logger.warning("langfuse_init_failed", error=str(exc))

    def _emit_to_langfuse(
        self,
        *,
        state: dict[str, Any],
        trace_record: dict[str, Any],
    ) -> None:
        if self._langfuse is None:
            return
        try:
            from langfuse import propagate_attributes

            model_meta = state.get("model_metadata") or {}
            capability = str(state.get("selected_capability") or "unknown")
            intent = str(state.get("intent") or "UNKNOWN")
            tenant_id = str(state.get("tenant_id") or "default")
            disc_meta = state.get("discovery_meta") or {}

            with propagate_attributes(
                user_id=str(state.get("user_id") or "anonymous"),
                session_id=str(state.get("conversation_id") or trace_record["trace_id"]),
                trace_name="chat-agent-orchestration",
                tags=[
                    f"tenant:{tenant_id}",
                    f"capability:{capability}",
                    f"intent:{intent}",
                    f"status:{trace_record['execution_status']}",
                ],
                metadata={
                    "correlation_trace_id": trace_record["trace_id"],
                    "tenant_id": tenant_id,
                },
            ):
                with self._langfuse.start_as_current_observation(
                    name="chat-agent-orchestration",
                    as_type="agent",
                    input=redact_payload({"user_query": state.get("user_query")}),
                    output=redact_payload(
                        {
                            "selected_tool_id": trace_record["selected_tool_id"],
                            "execution_status": trace_record["execution_status"],
                            "approval_status": trace_record["approval_status"],
                            "response": str(state.get("response") or "")[:500],
                        }
                    ),
                    metadata={
                        "latency_breakdown": trace_record["latency_breakdown"],
                        "estimated_cost_usd": trace_record["estimated_cost_usd"],
                    },
                ):
                    # 1. Intent Classification Generation (Bifrost 'fast' profile)
                    cls_meta = model_meta.get("classifier") or {}
                    cls_usage = cls_meta.get("usage") or {}
                    with self._langfuse.start_as_current_observation(
                        name="intent-classification",
                        as_type="generation",
                        model=str(cls_meta.get("model") or "heuristic_fallback"),
                        input=redact_payload({"user_query": state.get("user_query")}),
                        output={"intent": intent, "capability": capability},
                        usage_details={
                            "input": int(cls_usage.get("prompt_tokens", 0)),
                            "output": int(cls_usage.get("completion_tokens", 0)),
                            "total": int(cls_usage.get("total_tokens", 0)),
                        },
                        metadata={
                            "profile": "fast",
                            "via": cls_meta.get("via", "heuristic_fallback"),
                            "fallback_used": cls_meta.get("fallback_used", False),
                        },
                    ):
                        pass

                    # 2. Dynamic Tool Discovery Retriever (BM25 + Qdrant + Cross-Encoder)
                    with self._langfuse.start_as_current_observation(
                        name="dynamic-tool-discovery",
                        as_type="retriever",
                        input=redact_payload(
                            {
                                "query": state.get("user_query"),
                                "category_hint": disc_meta.get("category_hint"),
                            }
                        ),
                        output={
                            "selected_tools": trace_record["selected_tools"],
                            "total_indexed": disc_meta.get("total_indexed", 0),
                            "filtered_pool_size": disc_meta.get("filtered_pool_size", 0),
                            "broadened": disc_meta.get("broadened", False),
                        },
                    ):
                        pass

                    # 3. Execution Planning Generation (Bifrost 'planner' profile, top-K bound)
                    plan_meta = model_meta.get("planner") or {}
                    plan_usage = plan_meta.get("usage") or {}
                    with self._langfuse.start_as_current_observation(
                        name="execution-planning",
                        as_type="generation",
                        model=str(plan_meta.get("model") or "heuristic_fallback"),
                        input=redact_payload(
                            {
                                "query": state.get("user_query"),
                                "bound_tool_ids": [
                                    t.get("tool_id") for t in trace_record["selected_tools"]
                                ],
                            }
                        ),
                        output=redact_payload(
                            {
                                "selected_tool_id": trace_record["selected_tool_id"],
                                "tool_arguments": trace_record["arguments_redacted"],
                            }
                        ),
                        usage_details={
                            "input": int(plan_usage.get("prompt_tokens", 0)),
                            "output": int(plan_usage.get("completion_tokens", 0)),
                            "total": int(plan_usage.get("total_tokens", 0)),
                        },
                        metadata={
                            "profile": "planner",
                            "via": plan_meta.get("via", "heuristic_fallback"),
                            "fallback_used": plan_meta.get("fallback_used", False),
                        },
                    ):
                        pass

                    # 4. Guardrail & Approval Check
                    with self._langfuse.start_as_current_observation(
                        name="permission-and-risk-guardrail",
                        as_type="guardrail",
                        input={"tool_id": trace_record["selected_tool_id"]},
                        output={
                            "approval_status": trace_record["approval_status"],
                            "validation_errors": trace_record["validation_errors"],
                        },
                    ):
                        pass

                    # 5. Controlled Tool Execution
                    exec_status = trace_record["execution_status"]
                    with self._langfuse.start_as_current_observation(
                        name=f"tool-execution:{trace_record['selected_tool_id'] or 'none'}",
                        as_type="tool",
                        input=trace_record["arguments_redacted"],
                        output={"status": exec_status},
                        level="ERROR" if exec_status in ("FAILED", "BLOCKED") else "DEFAULT",
                    ):
                        pass

            self._langfuse.flush()
        except Exception as exc:
            logger.warning("langfuse_emit_failed", error=str(exc))

    def record_agent_trace(self, state: dict[str, Any], total_ms: int) -> dict[str, Any]:
        """Record a complete redacted request trace from final LangGraph AgentState."""
        trace_id = str(state.get("trace_id") or "")
        model_meta = state.get("model_metadata") or {}
        total_tokens = 0
        models_used: list[str] = []
        for stage_meta in model_meta.values():
            if isinstance(stage_meta, dict):
                usage = stage_meta.get("usage") or {}
                total_tokens += int(usage.get("total_tokens", 0))
                m = stage_meta.get("model")
                if m and m != "none":
                    models_used.append(str(m))

        primary_model = models_used[0] if models_used else "heuristic_fallback"
        cost_usd = _estimate_cost_usd(total_tokens, primary_model)

        exec_res = state.get("execution_results") or {}
        trace_record = {
            "trace_id": trace_id,
            "conversation_id": state.get("conversation_id"),
            "tenant_id": state.get("tenant_id"),
            "user_id": state.get("user_id"),
            "user_query": state.get("user_query"),
            "intent": state.get("intent"),
            "selected_capability": state.get("selected_capability"),
            "selected_tool_id": state.get("selected_tool_id"),
            "candidate_count": len(state.get("candidate_tools") or []),
            "selected_tools": [
                {
                    "tool_id": t.get("tool_id"),
                    "rerank_score": t.get("rerank_score"),
                    "executable": t.get("executable"),
                }
                for t in (state.get("selected_tools") or [])
            ],
            "arguments_redacted": redact_payload(state.get("tool_arguments") or {}),
            "approval_status": state.get("approval_status"),
            "execution_status": exec_res.get("status", "NONE"),
            "models_used": models_used,
            "total_tokens": total_tokens,
            "estimated_cost_usd": cost_usd,
            "latency_breakdown": {
                **(state.get("latency_breakdown") or {}),
                "total_ms": total_ms,
            },
            "validation_errors": state.get("validation_errors") or [],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        self._traces.insert(0, trace_record)
        if len(self._traces) > self._max_traces:
            self._traces = self._traces[: self._max_traces]

        self._emit_to_langfuse(state=state, trace_record=trace_record)
        return trace_record

    def list_traces(self, limit: int = 25) -> list[dict[str, Any]]:
        """Return recent redacted traces."""
        return self._traces[:limit]


_tracker_singleton: ObservabilityTracker | None = None


def get_observability_tracker() -> ObservabilityTracker:
    """Return singleton ObservabilityTracker."""
    global _tracker_singleton
    if _tracker_singleton is None:
        _tracker_singleton = ObservabilityTracker()
    return _tracker_singleton
