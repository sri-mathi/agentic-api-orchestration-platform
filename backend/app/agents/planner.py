"""Execution planner node binding only top-K discovered tools through Bifrost."""

import json
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from app.agents.state import AgentState
from app.llm_gateway.bifrost_client import BifrostClient, BifrostGatewayError


def _extract_args_heuristic(query: str, tool_id: str) -> dict[str, Any]:
    """Extract common parameters deterministically when Bifrost is offline."""
    q = query.strip()
    if tool_id == "paypal_create_invoice":
        amt_match = re.search(r"\$?\s*(\d+(?:\.\d{1,2})?)", q)
        cust_match = re.search(r"\b(customer_[a-zA-Z0-9_]+|user_[a-zA-Z0-9_]+|cust_[a-zA-Z0-9_]+)\b", q)
        return {
            "customer_id": cust_match.group(1) if cust_match else "customer_123",
            "amount": float(amt_match.group(1)) if amt_match else 50.0,
            "currency": "USD",
            "send": True,
        }
    if tool_id == "paypal_list_disputes":
        cust_match = re.search(r"\b(user_[a-zA-Z0-9_]+|customer_[a-zA-Z0-9_]+|cust_[a-zA-Z0-9_]+)\b", q)
        args: dict[str, Any] = {}
        if cust_match:
            args["customer_ref"] = cust_match.group(1)
        if "open" in q.lower():
            args["status"] = "OPEN"
        return args
    if tool_id == "analytics_total_sales":
        now = datetime.now(timezone.utc)
        first_this_month = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
        last_month_end = first_this_month
        last_month_start = (first_this_month - timedelta(days=1)).replace(day=1)
        if "last month" in q.lower() or "previous month" in q.lower():
            return {
                "start_date": last_month_start.date().isoformat(),
                "end_date": last_month_end.date().isoformat(),
            }
        return {}
    if tool_id == "rag_query_docs":
        return {"query": q}
    if tool_id == "system_search_executions":
        args = {"limit": 10}
        if "fail" in q.lower():
            args["status"] = "FAILED"
        return args
    if tool_id == "system_search_tools":
        return {"query": q}
    return {}


async def plan_execution(state: AgentState, bifrost: BifrostClient) -> dict[str, Any]:
    """Select the best tool from top-K candidates and plan arguments via Bifrost."""
    start = time.perf_counter()
    selected_tools = state.get("selected_tools") or []
    if not selected_tools:
        return {"selected_tool_id": None, "tool_arguments": {}, "needs_clarification": True}

    # Prefer executable tools when tied closely, otherwise top reranked tool
    executable_candidates = [t for t in selected_tools if t.get("executable")]
    default_tool = executable_candidates[0] if executable_candidates else selected_tools[0]

    tools_summary = [
        {
            "tool_id": t["tool_id"],
            "name": t["name"],
            "description": t["description"][:200],
            "executable": t.get("executable", False),
            "input_schema": t.get("input_schema", {}),
        }
        for t in selected_tools
    ]

    model_meta = dict(state.get("model_metadata") or {})
    chosen_id = default_tool["tool_id"]
    planned_args: dict[str, Any] = {}

    try:
        res = await bifrost.complete_json(
            profile_name="planner",
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Select the single best tool_id from the provided candidate tools and "
                        "extract valid JSON arguments matching its input_schema. "
                        "Return JSON: {\"tool_id\": \"...\", \"arguments\": {...}}.\n"
                        f"Candidates: {json.dumps(tools_summary)}"
                    ),
                },
                {"role": "user", "content": state["user_query"]},
            ],
            trace_id=state.get("trace_id"),
        )
        parsed = res["parsed"]
        candidate_ids = {t["tool_id"] for t in selected_tools}
        if parsed.get("tool_id") in candidate_ids:
            chosen_id = parsed["tool_id"]
        if isinstance(parsed.get("arguments"), dict):
            planned_args = parsed["arguments"]
        model_meta["planner"] = {
            "via": "bifrost",
            "model": res["model_used"],
            "fallback_used": res["fallback_used"],
            "usage": res.get("usage", {}),
        }
    except (BifrostGatewayError, Exception):
        planned_args = _extract_args_heuristic(state["user_query"], chosen_id)
        model_meta["planner"] = {"via": "heuristic_fallback", "model": "none"}

    latency = dict(state.get("latency_breakdown") or {})
    latency["planning_ms"] = int((time.perf_counter() - start) * 1000)

    return {
        "selected_tool_id": chosen_id,
        "tool_arguments": planned_args,
        "model_metadata": model_meta,
        "latency_breakdown": latency,
    }

