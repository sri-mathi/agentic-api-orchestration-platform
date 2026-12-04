"""Reproducible 119-tool vs 1,050-tool scalability benchmark and EVALUATION_REPORT.md generator."""

import asyncio
import json
import time
from pathlib import Path
from typing import Any

from app.agents.supervisor import _heuristic_classify
from app.database.connection import AsyncSessionLocal
from app.evaluation.benchmark import get_benchmark_runner
from app.evaluation.metrics import (
    ndcg_at_k,
    precision_at_k,
    recall_at_k,
    reciprocal_rank,
)
from app.registry.discovery import get_discovery_service


def _generate_synthetic_enterprise_tools(count: int = 931) -> list[dict[str, Any]]:
    """Generate realistic multi-service OpenAPI-shaped tool docs for 1,000+ scale testing."""
    services = [
        ("stripe", ["charges", "customers", "subscriptions", "payouts", "invoices"]),
        ("shopify", ["orders", "products", "inventory", "fulfillments", "customers"]),
        ("salesforce", ["leads", "opportunities", "accounts", "contacts", "cases"]),
        ("slack", ["channels", "messages", "users", "files", "workflows"]),
        ("hubspot", ["deals", "contacts", "tickets", "campaigns", "engagements"]),
    ]
    actions = ["list", "get", "create", "update", "delete", "search", "archive", "sync"]
    docs: list[dict[str, Any]] = []
    for i in range(count):
        svc, cats = services[i % len(services)]
        cat = cats[(i // len(services)) % len(cats)]
        act = actions[(i // (len(services) * len(cats))) % len(actions)]
        tid = f"{svc}_{act}_{cat}_{i + 1:04d}"
        method = "GET" if act in ("list", "get", "search") else "POST"
        endpoint = f"/v1/{cat}/{i + 1}"
        desc = f"{act.title()} {svc.title()} {cat} resource item #{i + 1} via REST API"
        docs.append(
            {
                "id": tid,
                "tool_id": tid,
                "name": f"{svc.title()} {act.title()} {cat.title()} {i + 1}",
                "description": desc,
                "service": svc,
                "category": cat,
                "http_method": method,
                "endpoint": endpoint,
                "input_schema": {"type": "object", "properties": {"id": {"type": "string"}}},
                "risk_level": "low" if method == "GET" else "medium",
                "requires_approval": False,
                "required_permissions": [f"{svc}:{cat}:{act}"],
                "execution_mode": "generic_rest",
                "execution_status": "registered",
                "executable": False,
                "enabled": True,
                "search_text": f"{tid} | {svc} {cat} | {method} {endpoint} | {desc}",
            }
        )
    return docs


async def run_scale_comparison() -> dict[str, Any]:
    runner = get_benchmark_runner()
    cases = runner.ensure_benchmark_file()

    # 1. Standard 119-tool benchmark
    async with AsyncSessionLocal() as db:
        report_119 = await runner.run(db, top_k=7)

    # 2. 1,050-tool scalability benchmark (119 real + 931 synthetic multi-service tools)
    discovery = get_discovery_service()
    async with AsyncSessionLocal() as db:
        await discovery.rebuild_indexes(db)

    base_docs = list(discovery.bm25._docs)
    extra_docs = _generate_synthetic_enterprise_tools(931)
    scaled_docs = base_docs + extra_docs

    discovery.bm25.build(scaled_docs, text_key="search_text")
    discovery.vector.rebuild(scaled_docs, text_key="search_text", id_key="tool_id")
    discovery._indexed_count = len(scaled_docs)
    allowed_all = {d["tool_id"] for d in scaled_docs}

    recalls, precisions, mrrs, ndcgs, latencies = [], [], [], [], []
    start = time.perf_counter()
    for case in cases:
        t0 = time.perf_counter()
        q = case["query"]
        bm25_hits = discovery.bm25.search(q, top_k=30, allowed_ids=allowed_all, id_key="tool_id")
        vec_hits = discovery.vector.search(q, top_k=30, allowed_ids=allowed_all)

        merged_map: dict[str, dict[str, Any]] = {}
        for r, it in enumerate(bm25_hits, start=1):
            merged_map[it["tool_id"]] = {**it, "bm25_score": it.get("bm25_score", 0.0), "vector_score": 0.0, "bm25_rank": r}
        for r, it in enumerate(vec_hits, start=1):
            tid = it["tool_id"]
            if tid in merged_map:
                merged_map[tid]["vector_score"] = it.get("vector_score", 0.0)
                merged_map[tid]["vector_rank"] = r
            else:
                merged_map[tid] = {**it, "bm25_score": 0.0, "vector_score": it.get("vector_score", 0.0), "vector_rank": r}
        max_rrf = 2.0 / 61.0
        merged_list = []
        for it in merged_map.values():
            rrf = (1.0 / (60.0 + it["bm25_rank"]) if "bm25_rank" in it else 0.0) + (
                1.0 / (60.0 + it["vector_rank"]) if "vector_rank" in it else 0.0
            )
            it["hybrid_score"] = round(
                0.4 * float(it["bm25_score"]) + 0.4 * float(it["vector_score"]) + 0.2 * (rrf / max_rrf),
                4,
            )
            merged_list.append(it)
        merged_list.sort(key=lambda x: x["hybrid_score"], reverse=True)
        reranked = discovery.reranker.rerank(q, merged_list[:30], text_key="search_text", top_k=7)
        latencies.append(int((time.perf_counter() - t0) * 1000))

        retrieved = [t["tool_id"] for t in reranked]
        expected = set(case["expected_tools"])
        recalls.append(recall_at_k(retrieved, expected, 7))
        precisions.append(precision_at_k(retrieved, expected, 7))
        mrrs.append(reciprocal_rank(retrieved, expected))
        ndcgs.append(ndcg_at_k(retrieved, expected, 7))

    # Restore 119-tool index cleanly
    async with AsyncSessionLocal() as db:
        await discovery.rebuild_indexes(db)

    baseline_tokens_1050 = len(scaled_docs) * 180
    dynamic_tokens_1050 = 7 * 180
    reduction_1050 = round((1 - (dynamic_tokens_1050 / baseline_tokens_1050)) * 100, 2)

    report_1050 = {
        "registry_size": len(scaled_docs),
        "total_queries": len(cases),
        "recall_at_k": round(sum(recalls) / len(recalls), 4),
        "precision_at_k": round(sum(precisions) / len(precisions), 4),
        "mrr": round(sum(mrrs) / len(mrrs), 4),
        "ndcg_at_k": round(sum(ndcgs) / len(ndcgs), 4),
        "avg_discovery_latency_ms": round(sum(latencies) / len(latencies), 2),
        "estimated_baseline_schema_tokens": baseline_tokens_1050,
        "estimated_dynamic_schema_tokens": dynamic_tokens_1050,
        "context_token_reduction_pct": reduction_1050,
        "duration_ms": int((time.perf_counter() - start) * 1000),
    }

    combined = {"scale_119": report_119, "scale_1050": report_1050}

    # Write reproducible EVALUATION_REPORT.md
    root_dir = Path(__file__).resolve().parents[2]
    md = f"""# Reproducible Evaluation & Scalability Report

**Generated:** {report_119["timestamp"]}  
**Benchmark Suite:** `data/benchmarks/benchmark_queries.json` ({report_119["total_queries"]} curated queries)  
**Top-K Bound to LLM:** `K = 7`

---

## 1. Retrieval & Token-Reduction Comparison (119 Tools vs. 1,050 Tools)

| Metric | 119 Tools (PayPal + Internal) | 1,050 Tools (Multi-Service Scale) |
| :--- | :--- | :--- |
| **Recall@7** | `{report_119["retrieval_metrics"]["recall_at_k"]}` | `{report_1050["recall_at_k"]}` |
| **Intent-Routed Recall@7** | `{report_119["retrieval_metrics"].get("intent_routed_recall_at_k", "-")}` | `—` |
| **Precision@7** | `{report_119["retrieval_metrics"]["precision_at_k"]}` | `{report_1050["precision_at_k"]}` |
| **MRR** | `{report_119["retrieval_metrics"]["mrr"]}` | `{report_1050["mrr"]}` |
| **NDCG@7** | `{report_119["retrieval_metrics"]["ndcg_at_k"]}` | `{report_1050["ndcg_at_k"]}` |
| **Avg Discovery Latency** | `{report_119["retrieval_metrics"]["avg_discovery_latency_ms"]} ms` | `{report_1050["avg_discovery_latency_ms"]} ms` |
| **Baseline Prompt Schema Tokens** | `{report_119["baseline_comparison"]["estimated_baseline_schema_tokens"]:,}` | `{report_1050["estimated_baseline_schema_tokens"]:,}` |
| **Dynamic Top-K Schema Tokens** | `{report_119["baseline_comparison"]["estimated_dynamic_schema_tokens"]:,}` | `{report_1050["estimated_dynamic_schema_tokens"]:,}` |
| **Context Token Reduction** | **`{report_119["baseline_comparison"]["context_token_reduction_pct"]}%`** | **`{report_1050["context_token_reduction_pct"]}%`** |

---

## 2. Recall@7 by Category (119-Tool Registry)

| Category | Recall@7 |
| :--- | :--- |
""" + "\n".join(
        f"| `{cat}` | `{score}` |"
        for cat, score in report_119["retrieval_metrics"]["recall_by_category"].items()
    ) + f"""

---

## 3. RAG Quality Metrics (`ragas` + Grounding)

| Metric | Measured Score |
| :--- | :--- |
| **Cases Evaluated** | `{report_119["rag_metrics"]["cases_evaluated"]}` |
| **Answer Grounding** | `{report_119["rag_metrics"]["answer_grounding"]}` |
| **Context Recall** | `{report_119["rag_metrics"]["context_recall"]}` |
| **Citation Correctness** | `{report_119["rag_metrics"]["citation_correctness"]}` |
| **RAGAS Framework Imported** | `{report_119["rag_metrics"]["ragas_framework_imported"]}` |

---

## 4. Reproduce This Report
```bash
cd backend
PYTHONPATH=. PAYPAL_ENV=MOCK HF_HUB_OFFLINE=1 ./.venv/bin/python scripts/run_scalability_benchmark.py
```
"""
    (root_dir / "EVALUATION_REPORT.md").write_text(md, encoding="utf-8")
    return combined


if __name__ == "__main__":
    out = asyncio.run(run_scale_comparison())
    print(json.dumps(out, indent=2))

