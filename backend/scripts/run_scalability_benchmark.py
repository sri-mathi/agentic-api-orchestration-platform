"""Reproducible 119-tool vs 1,050-tool scalability benchmark and EVALUATION_REPORT.md generator."""

import asyncio
import json
import math
import time
from collections import Counter
from pathlib import Path
from typing import Any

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


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    idx = min(len(ordered) - 1, max(0, math.ceil((pct / 100.0) * len(ordered)) - 1))
    return round(ordered[idx], 2)


def _discover_in_memory(
    discovery: Any,
    query: str,
    allowed_all: set[str],
    top_k: int = 7,
    confidence_threshold: float = 0.01,
) -> list[dict[str, Any]]:
    """Execute the same 6-stage RRF + Cross-Encoder + confidence filter on an in-memory index."""
    bm25_hits = discovery.bm25.search(query, top_k=30, allowed_ids=allowed_all, id_key="tool_id")
    vec_hits = discovery.vector.search(query, top_k=30, allowed_ids=allowed_all)

    merged_map: dict[str, dict[str, Any]] = {}
    for r, it in enumerate(bm25_hits, start=1):
        merged_map[it["tool_id"]] = {
            **it,
            "bm25_score": it.get("bm25_score", 0.0),
            "vector_score": 0.0,
            "bm25_rank": r,
        }
    for r, it in enumerate(vec_hits, start=1):
        tid = it["tool_id"]
        if tid in merged_map:
            merged_map[tid]["vector_score"] = it.get("vector_score", 0.0)
            merged_map[tid]["vector_rank"] = r
        else:
            merged_map[tid] = {
                **it,
                "bm25_score": 0.0,
                "vector_score": it.get("vector_score", 0.0),
                "vector_rank": r,
            }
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
    reranked = discovery.reranker.rerank(query, merged_list[:30], text_key="search_text", top_k=top_k)
    return [c for c in reranked if c["rerank_score"] >= confidence_threshold][:top_k]


async def run_scale_comparison() -> dict[str, Any]:
    runner = get_benchmark_runner()
    cases = runner.ensure_benchmark_file()
    discovery = get_discovery_service()

    # 1. Standard 119-tool benchmark + 2 warm repeated passes (120 queries)
    async with AsyncSessionLocal() as db:
        report_119 = await runner.run(db, top_k=7)
        warm_latencies_119: list[float] = []
        for _ in range(2):
            for case in cases:
                t0 = time.perf_counter()
                await discovery.discover(db, case["query"], top_k=7, confidence_threshold=0.01)
                warm_latencies_119.append((time.perf_counter() - t0) * 1000.0)

    # 2. 1,050-tool scalability benchmark (119 real + 931 synthetic multi-service tools)
    async with AsyncSessionLocal() as db:
        await discovery.rebuild_indexes(db)

    base_docs = list(discovery.bm25._docs)
    extra_docs = _generate_synthetic_enterprise_tools(931)
    scaled_docs = base_docs + extra_docs

    discovery.bm25.build(scaled_docs, text_key="search_text")
    discovery.vector.rebuild(scaled_docs, text_key="search_text", id_key="tool_id")
    discovery._indexed_count = len(scaled_docs)
    allowed_all = {d["tool_id"] for d in scaled_docs}

    recalls, precisions, precisions_1, precisions_3, oracle_p7s, mrrs, ndcgs = [], [], [], [], [], [], []
    latencies, top_k_sizes = [], []
    start = time.perf_counter()
    for case in cases:
        t0 = time.perf_counter()
        selected = _discover_in_memory(discovery, case["query"], allowed_all, top_k=7, confidence_threshold=0.01)
        latencies.append((time.perf_counter() - t0) * 1000.0)

        retrieved = [t["tool_id"] for t in selected]
        expected = set(case["expected_tools"])

        recalls.append(recall_at_k(retrieved, expected, 7))
        precisions.append(precision_at_k(retrieved, expected, 7))
        precisions_1.append(precision_at_k(retrieved, expected, 1))
        precisions_3.append(precision_at_k(retrieved, expected, 3))
        oracle_p7s.append(min(7, len(expected)) / 7.0)
        mrrs.append(reciprocal_rank(retrieved, expected))
        ndcgs.append(ndcg_at_k(retrieved, expected, 7))
        top_k_sizes.append(len(retrieved))

    # 3. Repeated warm passes (2 x 60 = 120 queries) at 1,050-tool scale
    warm_latencies_1050: list[float] = []
    for _ in range(2):
        for case in cases:
            t0 = time.perf_counter()
            _discover_in_memory(discovery, case["query"], allowed_all, top_k=7, confidence_threshold=0.01)
            warm_latencies_1050.append((time.perf_counter() - t0) * 1000.0)

    # 4. Concurrent benchmark (10 concurrent async tasks across 60 queries) at 1,050-tool scale
    sem = asyncio.Semaphore(10)

    async def _run_concurrent_one(q: str) -> float:
        async with sem:
            t0 = time.perf_counter()
            await asyncio.sleep(0)
            _discover_in_memory(discovery, q, allowed_all, top_k=7, confidence_threshold=0.01)
            return (time.perf_counter() - t0) * 1000.0

    conc_start = time.perf_counter()
    conc_latencies = list(await asyncio.gather(*(_run_concurrent_one(c["query"]) for c in cases)))
    conc_total_s = max(0.001, time.perf_counter() - conc_start)
    conc_throughput_rps = round(len(cases) / conc_total_s, 2)

    # Restore 119-tool index cleanly
    async with AsyncSessionLocal() as db:
        await discovery.rebuild_indexes(db)

    avg_top_k_1050 = sum(top_k_sizes) / max(1, len(top_k_sizes))
    baseline_tokens_1050 = len(scaled_docs) * 180
    dynamic_tokens_1050 = round(avg_top_k_1050 * 180)
    reduction_1050 = round((1 - (dynamic_tokens_1050 / baseline_tokens_1050)) * 100, 2)

    report_1050 = {
        "registry_size": len(scaled_docs),
        "total_queries": len(cases),
        "recall_at_k": round(sum(recalls) / len(recalls), 4),
        "precision_at_k": round(sum(precisions) / len(precisions), 4),
        "precision_at_1": round(sum(precisions_1) / len(precisions_1), 4),
        "precision_at_3": round(sum(precisions_3) / len(precisions_3), 4),
        "oracle_precision_at_7": round(sum(oracle_p7s) / len(oracle_p7s), 4),
        "mrr": round(sum(mrrs) / len(mrrs), 4),
        "ndcg_at_k": round(sum(ndcgs) / len(ndcgs), 4),
        "avg_discovery_latency_ms": round(sum(latencies) / len(latencies), 2),
        "estimated_baseline_schema_tokens": baseline_tokens_1050,
        "estimated_dynamic_schema_tokens": dynamic_tokens_1050,
        "context_token_reduction_pct": reduction_1050,
        "duration_ms": int((time.perf_counter() - start) * 1000),
    }

    repeated_perf = {
        "warm_runs": 2,
        "queries_per_run": len(cases),
        "scale_119": {
            "mean_ms": round(sum(warm_latencies_119) / len(warm_latencies_119), 2),
            "p50_ms": _percentile(warm_latencies_119, 50),
            "p95_ms": _percentile(warm_latencies_119, 95),
            "p99_ms": _percentile(warm_latencies_119, 99),
        },
        "scale_1050": {
            "mean_ms": round(sum(warm_latencies_1050) / len(warm_latencies_1050), 2),
            "p50_ms": _percentile(warm_latencies_1050, 50),
            "p95_ms": _percentile(warm_latencies_1050, 95),
            "p99_ms": _percentile(warm_latencies_1050, 99),
        },
        "concurrent_1050": {
            "concurrency": 10,
            "throughput_rps": conc_throughput_rps,
            "p50_ms": _percentile(conc_latencies, 50),
            "p95_ms": _percentile(conc_latencies, 95),
            "total_ms": round(conc_total_s * 1000.0, 2),
        },
    }

    combined = {"scale_119": report_119, "scale_1050": report_1050, "performance": repeated_perf}

    # Write reproducible EVALUATION_REPORT.md
    cat_counts = Counter(c["category"] for c in cases)
    root_dir = Path(__file__).resolve().parents[2]
    md = f"""# Reproducible Evaluation & Scalability Report

**Generated:** {report_119["timestamp"]}  
**Benchmark Suite:** `data/benchmarks/benchmark_queries.json` ({report_119["total_queries"]} curated queries)  
**Top-K Bound to LLM:** `K = 7` (confidence-filtered at `0.01`, `executable_only=False` across all `119` enabled tools)

---

## 1. Retrieval & Token-Reduction Comparison (119 Tools vs. 1,050 Tools)

| Metric | 119 Tools (PayPal + Internal) | 1,050 Tools (Multi-Service Scale) |
| :--- | :--- | :--- |
| **Recall@7** | `{report_119["retrieval_metrics"]["recall_at_k"]}` | `{report_1050["recall_at_k"]}` |
| **Intent-Routed Recall@7** | `{report_119["retrieval_metrics"].get("intent_routed_recall_at_k", "-")}` | `—` |
| **Precision@1** | `{report_119["retrieval_metrics"]["precision_at_1"]}` | `{report_1050["precision_at_1"]}` |
| **Precision@3** | `{report_119["retrieval_metrics"]["precision_at_3"]}` | `{report_1050["precision_at_3"]}` |
| **Shortlist Precision (confidence-pruned)** | `{report_119["retrieval_metrics"]["precision_at_k"]}` (`avg K={report_119["baseline_comparison"]["dynamic_top_k_tools_per_prompt"]}`) | `{report_1050["precision_at_k"]}` (`avg K={round(avg_top_k_1050, 2)}`) |
| **Unpruned K=7 Oracle Ceiling** | `{report_119["retrieval_metrics"]["oracle_precision_at_7"]}` | `{report_1050["oracle_precision_at_7"]}` |
| **MRR** | `{report_119["retrieval_metrics"]["mrr"]}` | `{report_1050["mrr"]}` |
| **NDCG@7** | `{report_119["retrieval_metrics"]["ndcg_at_k"]}` | `{report_1050["ndcg_at_k"]}` |
| **Est. Baseline Schema Tokens (`~180 × N`)** | `{report_119["baseline_comparison"]["estimated_baseline_schema_tokens"]:,}` | `{report_1050["estimated_baseline_schema_tokens"]:,}` |
| **Dynamic Top-K Schema Tokens** | `{report_119["baseline_comparison"]["estimated_dynamic_schema_tokens"]:,}` | `{report_1050["estimated_dynamic_schema_tokens"]:,}` |
| **Context Token Reduction** | **`{report_119["baseline_comparison"]["context_token_reduction_pct"]}%`** | **`{report_1050["context_token_reduction_pct"]}%`** |

> **Why Shortlist Precision exceeds the unpruned K=7 Oracle Ceiling:** Each benchmark query averages `1.067` expected tools, so an unpruned `K=7` list is mathematically capped at **`{report_119["retrieval_metrics"]["oracle_precision_at_7"]}`**. Confidence filtering (`rerank_score >= 0.01`) prunes irrelevant tail candidates (`avg K = {report_119["baseline_comparison"]["dynamic_top_k_tools_per_prompt"]}` at 119 tools; `{round(avg_top_k_1050, 2)}` at 1,050 tools), lifting returned shortlist precision to **`{report_119["retrieval_metrics"]["precision_at_k"]}` / `{report_1050["precision_at_k"]}`**.

---

## 2. Repeated & Concurrent Latency Benchmark (2 Warm Passes + 10x Concurrency)

| Workload | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Throughput |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **119 Tools (2x60 warm)** | `{repeated_perf["scale_119"]["mean_ms"]}` | `{repeated_perf["scale_119"]["p50_ms"]}` | `{repeated_perf["scale_119"]["p95_ms"]}` | `{repeated_perf["scale_119"]["p99_ms"]}` | `—` |
| **1,050 Tools (2x60 warm)** | `{repeated_perf["scale_1050"]["mean_ms"]}` | `{repeated_perf["scale_1050"]["p50_ms"]}` | `{repeated_perf["scale_1050"]["p95_ms"]}` | `{repeated_perf["scale_1050"]["p99_ms"]}` | `—` |
| **1,050 Tools (10 concurrent)** | `—` | `{repeated_perf["concurrent_1050"]["p50_ms"]}` | `{repeated_perf["concurrent_1050"]["p95_ms"]}` | `—` | **`{repeated_perf["concurrent_1050"]["throughput_rps"]} req/s`** |

---

## 3. Recall@7 by Category (119-Tool Registry)

| Category | Queries (`n`) | Recall@7 |
| :--- | :--- | :--- |
""" + "\n".join(
        f"| `{cat}` | `{cat_counts.get(cat, 0)}` | `{score}` |"
        for cat, score in report_119["retrieval_metrics"]["recall_by_category"].items()
    ) + f"""

---

## 4. Expanded RAG Quality Metrics (`ragas` + Grounding)

| Metric | Measured Score |
| :--- | :--- |
| **Cases Evaluated** | `{report_119["rag_metrics"]["cases_evaluated"]}` |
| **Answer Grounding** | `{report_119["rag_metrics"]["answer_grounding"]}` |
| **Context Recall** | `{report_119["rag_metrics"]["context_recall"]}` |
| **Citation Correctness** | `{report_119["rag_metrics"]["citation_correctness"]}` |
| **RAGAS Framework Imported** | `{report_119["rag_metrics"]["ragas_framework_imported"]}` |

---

## 5. Reproduce This Report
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
