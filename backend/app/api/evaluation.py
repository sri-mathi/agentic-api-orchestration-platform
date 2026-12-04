"""FastAPI router for Overview metrics, Langfuse traces, and Benchmark/RAGAS evaluation."""

from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.connection import check_db_health, get_db
from app.database.models import (
    Customer,
    Dispute,
    Invoice,
    Payment,
    Refund,
    ToolExecution,
    Transaction,
)
from app.evaluation.benchmark import get_benchmark_runner
from app.llm_gateway.health import check_bifrost_health
from app.observability.langfuse import get_observability_tracker
from app.registry.registry import ToolRegistryService

router = APIRouter(prefix="/api/evaluation", tags=["observability-evaluation"])


@router.get("/overview")
async def get_platform_overview(db: AsyncSession = Depends(get_db)) -> dict[str, Any]:
    """Return live platform health, tool registry stats, data counts, and recent executions."""
    db_health = await check_db_health()
    bifrost_health = await check_bifrost_health()
    tool_stats = await ToolRegistryService(db).get_stats()

    total_exec = (await db.execute(select(func.count(ToolExecution.id)))).scalar_one()
    success_exec = (
        await db.execute(
            select(func.count(ToolExecution.id)).where(ToolExecution.status == "SUCCESS")
        )
    ).scalar_one()
    failed_exec = (
        await db.execute(
            select(func.count(ToolExecution.id)).where(
                ToolExecution.status.in_(["FAILED", "BLOCKED"])
            )
        )
    ).scalar_one()
    avg_dur = (
        await db.execute(select(func.avg(ToolExecution.duration_ms)))
    ).scalar_one()

    recent_failures = (
        await db.execute(
            select(ToolExecution)
            .where(ToolExecution.status.in_(["FAILED", "BLOCKED", "APPROVAL_REQUIRED"]))
            .order_by(ToolExecution.created_at.desc())
            .limit(5)
        )
    ).scalars().all()

    data_counts = {
        "customers": (await db.execute(select(func.count(Customer.id)))).scalar_one(),
        "invoices": (await db.execute(select(func.count(Invoice.id)))).scalar_one(),
        "transactions": (await db.execute(select(func.count(Transaction.id)))).scalar_one(),
        "payments": (await db.execute(select(func.count(Payment.id)))).scalar_one(),
        "disputes": (await db.execute(select(func.count(Dispute.id)))).scalar_one(),
        "refunds": (await db.execute(select(func.count(Refund.id)))).scalar_one(),
    }

    return {
        "health": {
            "postgresql": db_health,
            "bifrost": bifrost_health,
        },
        "tool_stats": tool_stats,
        "execution_summary": {
            "total": total_exec,
            "success": success_exec,
            "failed_or_blocked": failed_exec,
            "success_rate": round((success_exec / total_exec) * 100, 2) if total_exec else 100.0,
            "avg_duration_ms": round(float(avg_dur or 0.0), 2),
        },
        "recent_failures": [
            {
                "id": r.id,
                "tool_id": r.tool_id,
                "status": r.status,
                "error_message": r.error_message,
                "created_at": r.created_at.isoformat(),
            }
            for r in recent_failures
        ],
        "data_counts": data_counts,
    }


@router.get("/traces")
async def get_recent_traces(limit: int = Query(default=25, ge=1, le=100)) -> dict[str, Any]:
    """Return recent redacted Langfuse/observability traces."""
    traces = get_observability_tracker().list_traces(limit=limit)
    return {"traces": traces, "count": len(traces)}


@router.get("/history")
async def get_benchmark_history() -> dict[str, Any]:
    """Return past benchmark run reports."""
    history = get_benchmark_runner().get_history()
    return {"runs": history, "count": len(history)}


@router.post("/run")
async def run_benchmark_suite(
    top_k: int = Query(default=7, ge=1, le=20),
    db: AsyncSession = Depends(get_db),
) -> dict[str, Any]:
    """Run the 60-query benchmark + RAGAS evaluation and return measured metrics."""
    runner = get_benchmark_runner()
    return await runner.run(db, top_k=top_k)

