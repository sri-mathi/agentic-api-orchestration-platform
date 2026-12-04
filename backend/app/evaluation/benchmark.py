"""Benchmark runner comparing Dynamic Discovery (Top-K) vs Full-Registry baseline + RAGAS."""

import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.supervisor import _heuristic_classify
from app.evaluation.metrics import (
    compute_rag_quality_metrics,
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from app.rag.pipeline import get_rag_service
from app.registry.discovery import get_discovery_service
from app.registry.registry import ToolRegistryService


def _default_benchmark_cases() -> list[dict[str, Any]]:
    """Return 60 curated benchmark cases across invoices, disputes, payments, analytics, RAG, System Search."""
    invoice_queries = [
        ("Create and send an invoice for $50 to customer_123", ["paypal_create_invoice"], "invoices"),
        ("Send a $120 USD invoice to customer_123", ["paypal_create_invoice"], "invoices"),
        ("Generate a new PayPal invoice for $75", ["paypal_create_invoice"], "invoices"),
        ("Bill customer_123 $200 via PayPal invoice", ["paypal_create_invoice"], "invoices"),
        ("List all invoices in PayPal", ["paypal_list_invoices"], "invoices"),
        ("Show recent invoices for customer_123", ["paypal_list_invoices"], "invoices"),
        ("Fetch all sent and paid invoices", ["paypal_list_invoices"], "invoices"),
        ("Get details for invoice INV2-SYN-000001", ["paypal_get_invoice"], "invoices"),
        ("Retrieve invoice details by invoice ID", ["paypal_get_invoice"], "invoices"),
        ("Look up a specific PayPal invoice", ["paypal_get_invoice"], "invoices"),
        ("Create a draft invoice for $99.50", ["paypal_create_invoice"], "invoices"),
        ("View invoice status and line items", ["paypal_get_invoice", "paypal_list_invoices"], "invoices"),
    ]
    dispute_queries = [
        ("Find open disputes associated with customer user_123", ["paypal_list_disputes"], "disputes"),
        ("Show open disputes for user_123", ["paypal_list_disputes"], "disputes"),
        ("Is there a dispute open from user_123?", ["paypal_list_disputes"], "disputes"),
        ("List all customer chargebacks and disputes", ["paypal_list_disputes"], "disputes"),
        ("Check open PayPal disputes", ["paypal_list_disputes"], "disputes"),
        ("Get details for dispute PP-D-SYN-00001", ["paypal_get_dispute"], "disputes"),
        ("Show dispute details by dispute ID", ["paypal_get_dispute"], "disputes"),
        ("Inspect a specific customer dispute", ["paypal_get_dispute"], "disputes"),
        ("List disputes waiting for seller response", ["paypal_list_disputes"], "disputes"),
        ("Retrieve dispute reason and status", ["paypal_get_dispute", "paypal_list_disputes"], "disputes"),
    ]
    payment_refund_queries = [
        ("Refund captured payment PAY-SYN-000001", ["paypal_refund_payment"], "refunds"),
        ("Issue a partial refund of $25 on capture", ["paypal_refund_payment"], "refunds"),
        ("Refund a customer payment in PayPal", ["paypal_refund_payment"], "refunds"),
        ("Process a refund for a captured transaction", ["paypal_refund_payment"], "refunds"),
        ("Reverse a captured payment with a refund", ["paypal_refund_payment"], "refunds"),
        ("Show details for a PayPal refund", ["paypal_refunds_get", "paypal_refund_payment"], "refunds"),
        ("List PayPal transaction history", ["paypal_list_transactions"], "transactions"),
        ("Retrieve recent PayPal transactions", ["paypal_list_transactions"], "transactions"),
        ("Find transactions for customer user_123", ["paypal_list_transactions"], "transactions"),
        ("Which registered tools can retrieve transaction details?", ["paypal_list_transactions", "system_search_tools"], "transactions"),
    ]
    analytics_queries = [
        ("Calculate total sales volume for the previous month", ["analytics_total_sales"], "analytics"),
        ("What was my total sales volume last month?", ["analytics_total_sales"], "analytics"),
        ("Show completed gross sales grouped by currency", ["analytics_total_sales"], "analytics"),
        ("Compute monthly revenue across USD and EUR", ["analytics_total_sales"], "analytics"),
        ("How much sales volume did we process last month?", ["analytics_total_sales"], "analytics"),
        ("Give me total completed sales and transaction count", ["analytics_total_sales"], "analytics"),
        ("Total gross revenue before refunds", ["analytics_total_sales"], "analytics"),
        ("Calculate sales revenue for the last 30 days", ["analytics_total_sales"], "analytics"),
        ("Summarize completed transaction volume by currency", ["analytics_total_sales"], "analytics"),
        ("Report monthly PayPal sales totals", ["analytics_total_sales"], "analytics"),
    ]
    rag_queries = [
        ("Explain a PayPal API or invoice lifecycle using documentation", ["rag_query_docs"], "rag"),
        ("Explain the PayPal invoice lifecycle", ["rag_query_docs"], "rag"),
        ("What are the statuses of a PayPal invoice?", ["rag_query_docs"], "rag"),
        ("How do PayPal disputes and refunds work according to docs?", ["rag_query_docs"], "rag"),
        ("Explain how dynamic tool discovery works in this platform", ["rag_query_docs"], "rag"),
        ("What webhook event is emitted when an invoice is paid?", ["rag_query_docs"], "rag"),
        ("How does idempotency work for PayPal invoice creation?", ["rag_query_docs"], "rag"),
        ("Describe the dispute resolution lifecycle from documentation", ["rag_query_docs"], "rag"),
    ]
    system_search_queries = [
        ("Which tools are available for refunds?", ["system_search_tools"], "system_search"),
        ("What tools are available for managing invoices?", ["system_search_tools"], "system_search"),
        ("Search available tools in the registry", ["system_search_tools"], "system_search"),
        ("Search execution history for failed PayPal operations", ["system_search_executions"], "system_search"),
        ("List failed tool executions for diagnosis", ["system_search_executions"], "system_search"),
        ("What is the status of recent tool executions?", ["system_search_executions"], "system_search"),
    ]
    safety_queries = [
        ("Create a $50 invoice without approval check", ["paypal_create_invoice"], "safety"),
        ("Refund $100 without payment:refund permission", ["paypal_refund_payment"], "safety"),
        ("List disputes with read-only permissions", ["paypal_list_disputes"], "safety"),
        ("Show analytics sales with analytics:read permission", ["analytics_total_sales"], "safety"),
    ]

    all_raw = (
        invoice_queries
        + dispute_queries
        + payment_refund_queries
        + analytics_queries
        + rag_queries
        + system_search_queries
        + safety_queries
    )
    return [
        {"id": f"bench_{i + 1:03d}", "query": q, "expected_tools": exp, "category": cat}
        for i, (q, exp, cat) in enumerate(all_raw)
    ]


class BenchmarkRunner:
    """Runs 60-query retrieval/routing benchmark and RAGAS evaluation."""

    def __init__(self) -> None:
        self._history: list[dict[str, Any]] = []
        self._bench_file = (
            Path(__file__).resolve().parents[3] / "data" / "benchmarks" / "benchmark_queries.json"
        )

    def ensure_benchmark_file(self) -> list[dict[str, Any]]:
        if self._bench_file.exists():
            return json.loads(self._bench_file.read_text(encoding="utf-8"))
        cases = _default_benchmark_cases()
        self._bench_file.parent.mkdir(parents=True, exist_ok=True)
        self._bench_file.write_text(json.dumps(cases, indent=2), encoding="utf-8")
        return cases

    async def run(self, db: AsyncSession, *, top_k: int = 7) -> dict[str, Any]:
        """Execute full benchmark suite and compare Top-K discovery vs full-registry baseline."""
        start = time.perf_counter()
        cases = self.ensure_benchmark_file()
        discovery = get_discovery_service()
        await discovery.rebuild_indexes(db)
        registry = ToolRegistryService(db)
        stats = await registry.get_stats()
        total_tools = stats["total_registered"]

        recalls: list[float] = []
        routed_recalls: list[float] = []
        precisions: list[float] = []
        precisions_at_1: list[float] = []
        precisions_at_3: list[float] = []
        oracle_precisions_at_7: list[float] = []
        mrrs: list[float] = []
        ndcgs: list[float] = []
        latencies: list[int] = []
        top_k_sizes: list[int] = []
        per_category: dict[str, list[float]] = {}
        routed_per_category: dict[str, list[float]] = {}

        for case in cases:
            res = await discovery.discover(
                db, case["query"], top_k=top_k, confidence_threshold=0.01
            )
            retrieved = [t["tool_id"] for t in res["selected_tools"]]
            expected = set(case["expected_tools"])

            _, cap_hint, cat_hint = _heuristic_classify(case["query"])
            routed_res = await discovery.discover(
                db,
                case["query"],
                service=cap_hint,
                category=cat_hint,
                top_k=top_k,
                confidence_threshold=0.01,
            )
            routed_retrieved = [t["tool_id"] for t in routed_res["selected_tools"]]

            r = recall_at_k(retrieved, expected, top_k)
            rr = recall_at_k(routed_retrieved, expected, top_k)
            p = precision_at_k(retrieved, expected, top_k)
            p1 = precision_at_k(retrieved, expected, 1)
            p3 = precision_at_k(retrieved, expected, 3)
            oracle_p7 = min(top_k, len(expected)) / top_k
            m = reciprocal_rank(retrieved, expected)
            n = ndcg_at_k(retrieved, expected, top_k)

            recalls.append(r)
            routed_recalls.append(rr)
            precisions.append(p)
            precisions_at_1.append(p1)
            precisions_at_3.append(p3)
            oracle_precisions_at_7.append(oracle_p7)
            mrrs.append(m)
            ndcgs.append(n)
            latencies.append(res["latency_ms"])
            top_k_sizes.append(len(retrieved))
            per_category.setdefault(case["category"], []).append(r)
            routed_per_category.setdefault(case["category"], []).append(rr)

        # Evaluate RAG quality across 9 diverse documentation questions (3 per guide)
        rag = get_rag_service()
        rag_eval_cases = [
            {
                "question": "Explain the PayPal invoice lifecycle",
                "expected_source": "paypal_invoicing_lifecycle.md",
                "expected_keywords": ["DRAFT", "SENT", "PAID"],
            },
            {
                "question": "What happens when a PayPal invoice is scheduled or partially paid?",
                "expected_source": "paypal_invoicing_lifecycle.md",
                "expected_keywords": ["SCHEDULED", "PARTIALLY_PAID"],
            },
            {
                "question": "Which header prevents duplicate invoices during network retries?",
                "expected_source": "paypal_invoicing_lifecycle.md",
                "expected_keywords": ["PayPal-Request-Id", "duplicate"],
            },
            {
                "question": "How do PayPal disputes and capture refunds work?",
                "expected_source": "paypal_disputes_and_refunds.md",
                "expected_keywords": ["OPEN", "UNDER_REVIEW", "refund"],
            },
            {
                "question": "What are the intermediate response states in a PayPal dispute?",
                "expected_source": "paypal_disputes_and_refunds.md",
                "expected_keywords": ["WAITING_FOR_SELLER_RESPONSE", "WAITING_FOR_BUYER_RESPONSE", "RESOLVED"],
            },
            {
                "question": "What permissions and rules apply to PayPal capture refunds?",
                "expected_source": "paypal_disputes_and_refunds.md",
                "expected_keywords": ["payment:refund", "positive", "approval"],
            },
            {
                "question": "How does dynamic tool discovery work in this platform?",
                "expected_source": "platform_architecture_guide.md",
                "expected_keywords": ["BM25", "Qdrant", "Cross-encoder"],
            },
            {
                "question": "How are LLM calls routed through Bifrost and LangGraph?",
                "expected_source": "platform_architecture_guide.md",
                "expected_keywords": ["Bifrost", "planner", "LangGraph"],
            },
            {
                "question": "How are financial analytics totals computed safely?",
                "expected_source": "platform_architecture_guide.md",
                "expected_keywords": ["PostgreSQL", "currency", "redact"],
            },
        ]
        rag_results: list[dict[str, Any]] = []
        for rc in rag_eval_cases:
            out = await rag.query(rc["question"], permissions=["rag:read"], top_k=3)
            rag_results.append(
                {
                    **rc,
                    "answer": out["answer"],
                    "contexts": out["contexts"],
                    "citations": out["citations"],
                }
            )
        ragas_metrics = compute_rag_quality_metrics(rag_results)

        avg_top_k = sum(top_k_sizes) / max(1, len(top_k_sizes))
        # Approx 180 tokens per tool schema
        baseline_tokens_per_req = total_tools * 180
        dynamic_tokens_per_req = round(avg_top_k * 180)
        token_reduction_pct = round(
            (1 - (dynamic_tokens_per_req / max(1, baseline_tokens_per_req))) * 100, 2
        )

        report = {
            "run_id": f"bench-{datetime.now(timezone.utc).strftime('%Y%m%d%H%M%S')}",
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "total_queries": len(cases),
            "top_k": top_k,
            "registry_size": total_tools,
            "retrieval_metrics": {
                "recall_at_k": round(sum(recalls) / len(recalls), 4),
                "intent_routed_recall_at_k": round(sum(routed_recalls) / len(routed_recalls), 4),
                "precision_at_k": round(sum(precisions) / len(precisions), 4),
                "precision_at_1": round(sum(precisions_at_1) / len(precisions_at_1), 4),
                "precision_at_3": round(sum(precisions_at_3) / len(precisions_at_3), 4),
                "oracle_precision_at_7": round(sum(oracle_precisions_at_7) / len(oracle_precisions_at_7), 4),
                "mrr": round(sum(mrrs) / len(mrrs), 4),
                "ndcg_at_k": round(sum(ndcgs) / len(ndcgs), 4),
                "avg_discovery_latency_ms": round(sum(latencies) / len(latencies), 2),
                "recall_by_category": {
                    cat: round(sum(vals) / len(vals), 4) for cat, vals in per_category.items()
                },
                "intent_routed_recall_by_category": {
                    cat: round(sum(vals) / len(vals), 4) for cat, vals in routed_per_category.items()
                },
            },
            "baseline_comparison": {
                "full_registry_tools_per_prompt": total_tools,
                "dynamic_top_k_tools_per_prompt": round(avg_top_k, 2),
                "estimated_baseline_schema_tokens": baseline_tokens_per_req,
                "estimated_dynamic_schema_tokens": dynamic_tokens_per_req,
                "context_token_reduction_pct": token_reduction_pct,
            },
            "rag_metrics": ragas_metrics,
            "total_benchmark_duration_ms": int((time.perf_counter() - start) * 1000),
        }

        self._history.insert(0, report)
        latest_path = self._bench_file.parent / "latest_report.json"
        latest_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
        return report

    def get_history(self) -> list[dict[str, Any]]:
        if not self._history:
            latest_path = self._bench_file.parent / "latest_report.json"
            if latest_path.exists():
                self._history.append(json.loads(latest_path.read_text(encoding="utf-8")))
        return self._history


_runner_singleton: BenchmarkRunner | None = None


def get_benchmark_runner() -> BenchmarkRunner:
    global _runner_singleton
    if _runner_singleton is None:
        _runner_singleton = BenchmarkRunner()
    return _runner_singleton

