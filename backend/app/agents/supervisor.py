"""Intent classification and capability routing node using Bifrost fast profile."""

import time
from typing import Any

from app.agents.state import AgentState
from app.llm_gateway.bifrost_client import BifrostClient, BifrostGatewayError


def _heuristic_classify(query: str) -> tuple[str, str, str | None]:
    """Deterministic fallback intent classifier when Bifrost gateway is offline."""
    q = query.lower()
    if any(k in q for k in ("explain", "documentation", "lifecycle", "how does", "what is", "guide")):
        return "RAG_DOCS", "rag", "documentation"
    if any(k in q for k in ("which tool", "available tool", "registered tool", "what tools", "execution history", "failed", "status of")):
        return "SYSTEM_SEARCH", "system_search", None
    if any(k in q for k in ("total sales", "sales volume", "revenue", "last month", "analytics")):
        return "ANALYTICS_SALES", "analytics", "analytics"
    if any(k in q for k in ("dispute", "chargeback")):
        return "LIST_DISPUTES", "paypal", "disputes"
    if any(k in q for k in ("create", "send")) and "invoice" in q:
        return "CREATE_INVOICE", "paypal", "invoices"
    if "refund" in q:
        return "REFUND_PAYMENT", "paypal", "refunds"
    if "transaction" in q:
        return "LIST_TRANSACTIONS", "paypal", "transactions"
    if "invoice" in q:
        return "LIST_INVOICES", "paypal", "invoices"
    return "GENERAL_REQUEST", "paypal", None


async def understand_and_classify(state: AgentState, bifrost: BifrostClient) -> dict[str, Any]:
    """Classify user intent and capability using Bifrost 'fast' profile."""
    start = time.perf_counter()
    query = state["user_query"]
    trace_id = state.get("trace_id", "")

    system_prompt = (
        "Classify the user request into JSON with keys: "
        "'intent' (CREATE_INVOICE, LIST_DISPUTES, ANALYTICS_SALES, RAG_DOCS, SYSTEM_SEARCH, "
        "LIST_TRANSACTIONS, REFUND_PAYMENT, GENERAL_REQUEST), "
        "'capability' (paypal, analytics, rag, system_search), and "
        "'category_hint' (invoices, disputes, transactions, refunds, analytics, documentation, introspection, audit, or null)."
    )

    model_meta = dict(state.get("model_metadata") or {})
    try:
        res = await bifrost.complete_json(
            profile_name="fast",
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": query},
            ],
            trace_id=trace_id,
        )
        parsed = res["parsed"]
        intent = str(parsed.get("intent", "GENERAL_REQUEST"))
        capability = str(parsed.get("capability", "paypal"))
        category_hint = parsed.get("category_hint")
        model_meta["classifier"] = {
            "via": "bifrost",
            "model": res["model_used"],
            "fallback_used": res["fallback_used"],
            "usage": res.get("usage", {}),
        }
    except (BifrostGatewayError, Exception):
        intent, capability, category_hint = _heuristic_classify(query)
        model_meta["classifier"] = {"via": "heuristic_fallback", "model": "none"}

    latency = dict(state.get("latency_breakdown") or {})
    latency["classification_ms"] = int((time.perf_counter() - start) * 1000)

    return {
        "intent": intent,
        "selected_capability": capability,
        "discovery_meta": {"category_hint": category_hint},
        "model_metadata": model_meta,
        "latency_breakdown": latency,
    }

