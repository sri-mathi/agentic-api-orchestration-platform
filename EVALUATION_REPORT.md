# Reproducible Evaluation & Scalability Report

**Generated:** 2026-12-04T13:22:32.827309+00:00  
**Benchmark Suite:** `data/benchmarks/benchmark_queries.json` (60 curated queries)  
**Top-K Bound to LLM:** `K = 7` (confidence-filtered at `0.01`)

---

## 1. Retrieval & Token-Reduction Comparison (119 Tools vs. 1,050 Tools)

| Metric | 119 Tools (PayPal + Internal) | 1,050 Tools (Multi-Service Scale) |
| :--- | :--- | :--- |
| **Recall@7** | `0.8333` | `0.8` |
| **Intent-Routed Recall@7** | `0.75` | `—` |
| **Precision@1** | `0.6` | `0.6` |
| **Precision@3** | `0.475` | `0.4694` |
| **Precision@7** | `0.4305` | `0.4295` |
| **Oracle Precision@7 Ceiling** | `0.1524` | `0.1524` |
| **MRR** | `0.6833` | `0.6736` |
| **NDCG@7** | `0.7075` | `0.692` |
| **Baseline Prompt Schema Tokens** | `21,420` | `189,000` |
| **Dynamic Top-K Schema Tokens** | `642` | `600` |
| **Context Token Reduction** | **`97.0%`** | **`99.68%`** |

> **Why Precision@7 is bounded:** Each benchmark query has an average of `1.067` expected tools, so an unconditional `K=7` list has a theoretical **Oracle Precision@7 ceiling of `0.1524`**. Confidence filtering (`rerank_score >= 0.01`) prunes irrelevant tail candidates, lifting actual `Precision@7` above the fixed-K ceiling while preserving `Recall@7`.

---

## 2. Repeated & Concurrent Latency Benchmark (2 Warm Passes + 10x Concurrency)

| Workload | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Throughput |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **119 Tools (2x60 warm)** | `564.0` | `562.82` | `670.93` | `750.22` | `—` |
| **1,050 Tools (2x60 warm)** | `473.45` | `493.05` | `623.42` | `661.35` | `—` |
| **1,050 Tools (10 concurrent)** | `—` | `2593.68` | `4877.87` | `—` | **`2.12 req/s`** |

---

## 3. Recall@7 by Category (119-Tool Registry)

| Category | Recall@7 |
| :--- | :--- |
| `invoices` | `0.5833` |
| `disputes` | `0.8` |
| `refunds` | `1.0` |
| `transactions` | `0.75` |
| `analytics` | `1.0` |
| `rag` | `1.0` |
| `system_search` | `0.6667` |
| `safety` | `1.0` |

---

## 4. Expanded RAG Quality Metrics (`ragas` + Grounding)

| Metric | Measured Score |
| :--- | :--- |
| **Cases Evaluated** | `9` |
| **Answer Grounding** | `1.0` |
| **Context Recall** | `1.0` |
| **Citation Correctness** | `1.0` |
| **RAGAS Framework Imported** | `True` |

---

## 5. Reproduce This Report
```bash
cd backend
PYTHONPATH=. PAYPAL_ENV=MOCK HF_HUB_OFFLINE=1 ./.venv/bin/python scripts/run_scalability_benchmark.py
```
