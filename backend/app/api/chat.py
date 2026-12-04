"""FastAPI router for LangGraph conversational agent orchestration."""

from datetime import datetime, timezone
from typing import Any
from uuid import uuid4

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.graph import AgentOrchestrator
from app.agents.state import AgentState
from app.database.connection import get_db
from app.database.models import Conversation

router = APIRouter(prefix="/api/chat", tags=["agent-chat"])

_orchestrator_singleton: AgentOrchestrator | None = None


def get_orchestrator() -> AgentOrchestrator:
    global _orchestrator_singleton
    if _orchestrator_singleton is None:
        _orchestrator_singleton = AgentOrchestrator()
    return _orchestrator_singleton


class ChatRequest(BaseModel):
    """Natural-language request to the hierarchical agentic platform."""

    user_query: str = Field(..., min_length=1)
    conversation_id: str | None = None
    tenant_id: str = "default"
    user_id: str = "user_123"
    permissions: list[str] = Field(
        default_factory=lambda: [
            "invoice:create",
            "invoice:read",
            "dispute:read",
            "transaction:read",
            "analytics:read",
            "rag:read",
            "system:read",
            "audit:read",
        ]
    )
    approved: bool = False


@router.post("")
async def chat_endpoint(
    body: ChatRequest,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Run LangGraph workflow: intent -> discovery -> plan -> validate -> approve -> execute."""
    conv_id = body.conversation_id or f"conv-{uuid4().hex[:12]}"
    trace_id = f"trace-{uuid4().hex[:12]}"

    now = datetime.now(timezone.utc)
    stmt = (
        pg_insert(Conversation)
        .values(
            id=str(uuid4()),
            conversation_id=conv_id,
            tenant_id=body.tenant_id,
            user_id=body.user_id,
            title=body.user_query[:120],
            state_ref=trace_id,
            created_at=now,
            updated_at=now,
        )
        .on_conflict_do_update(
            index_elements=["conversation_id"],
            set_={"state_ref": trace_id, "updated_at": now},
        )
    )
    await db.execute(stmt)

    initial_state: AgentState = {
        "user_query": body.user_query,
        "conversation_id": conv_id,
        "tenant_id": body.tenant_id,
        "user_id": body.user_id,
        "permissions": body.permissions,
        "approved": body.approved,
        "trace_id": trace_id,
        "latency_breakdown": {},
        "model_metadata": {},
    }

    orchestrator = get_orchestrator()
    final_state = await orchestrator.run(db, initial_state)

    return {
        "conversation_id": conv_id,
        "trace_id": trace_id,
        "intent": final_state.get("intent"),
        "selected_capability": final_state.get("selected_capability"),
        "selected_tools": [
            {
                "tool_id": t["tool_id"],
                "name": t["name"],
                "rerank_score": t.get("rerank_score"),
                "executable": t.get("executable"),
            }
            for t in (final_state.get("selected_tools") or [])
        ],
        "selected_tool_id": final_state.get("selected_tool_id"),
        "tool_arguments": final_state.get("tool_arguments"),
        "validation_errors": final_state.get("validation_errors", []),
        "approval_status": final_state.get("approval_status"),
        "execution_results": final_state.get("execution_results"),
        "discovery_meta": final_state.get("discovery_meta"),
        "model_metadata": final_state.get("model_metadata"),
        "latency_breakdown": final_state.get("latency_breakdown"),
        "response": final_state.get("response"),
    }


@router.get("/conversations")
async def list_conversations(
    tenant_id: str | None = None,
    limit: int = 20,
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """List persisted conversations."""
    stmt = select(Conversation)
    if tenant_id:
        stmt = stmt.where(Conversation.tenant_id == tenant_id)
    rows = (
        await db.execute(stmt.order_by(Conversation.updated_at.desc()).limit(min(50, limit)))
    ).scalars().all()
    return {
        "items": [
            {
                "conversation_id": r.conversation_id,
                "tenant_id": r.tenant_id,
                "user_id": r.user_id,
                "title": r.title,
                "state_ref": r.state_ref,
                "updated_at": r.updated_at.isoformat(),
            }
            for r in rows
        ]
    }

