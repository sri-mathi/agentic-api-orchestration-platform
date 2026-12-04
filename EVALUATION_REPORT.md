# Reproducible Evaluation & Scalability Report

**Generated:** 2026-12-04T13:22:32.827309+00:00  
**Benchmark Suite:** `data/benchmarks/benchmark_queries.json` (60 curated queries)  
**Top-K Bound to LLM:** `K = 7` (confidence-filtered at `0.01`, `executable_only=False` across all `119` enabled tools)

---

## 1. Retrieval & Token-Reduction Comparison (119 Tools vs. 1,050 Tools)

| Metric | 119 Tools (PayPal + Internal) | 1,050 Tools (Multi-Service Scale) |
| :--- | :--- | :--- |
| **Recall@7** | `0.8333` | `0.8` |
| **Intent-Routed Recall@7** | `0.75` | `—` |
| **Precision@1** | `0.6` | `0.6` |
| **Precision@3** | `0.475` | `0.4694` |
| **Shortlist Precision (confidence-pruned)** | `0.4305` (`avg K=3.57`) | `0.4295` (`avg K=3.33`) |
| **Unpruned K=7 Oracle Ceiling** | `0.1524` | `0.1524` |
| **MRR** | `0.6833` | `0.6736` |
| **NDCG@7** | `0.7075` | `0.692` |
| **Est. Baseline Schema Tokens (`~180 × N`)** | `21,420` | `189,000` |
| **Dynamic Top-K Schema Tokens** | `642` | `600` |
| **Context Token Reduction** | **`97.0%`** | **`99.68%`** |

> **Why Shortlist Precision exceeds the unpruned K=7 Oracle Ceiling:** Each benchmark query averages `1.067` expected tools, so an unpruned `K=7` list is mathematically capped at **`0.1524`**. Confidence filtering (`rerank_score >= 0.01`) prunes irrelevant tail candidates (`avg K = 3.57` at 119 tools; `3.33` at 1,050 tools), lifting returned shortlist precision to **`0.4305` / `0.4295`**.

---

## 2. Repeated & Concurrent Latency Benchmark (2 Warm Passes + 10x Concurrency)

| Workload | Mean (ms) | p50 (ms) | p95 (ms) | p99 (ms) | Throughput |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **119 Tools (2x60 warm)** | `564.0` | `562.82` | `670.93` | `750.22` | `—` |
| **1,050 Tools (2x60 warm)** | `473.45` | `493.05` | `623.42` | `661.35` | `—` |
| **1,050 Tools (10 concurrent)** | `—` | `2593.68` | `4877.87` | `—` | **`2.12 req/s`** |

---

## 3. Recall@7 by Category (119-Tool Registry)

| Category | Queries (`n`) | Recall@7 |
| :--- | :--- | :--- |
| `invoices` | `12` | `0.5833` |
| `disputes` | `10` | `0.8` |
| `refunds` | `6` | `1.0` |
| `transactions` | `4` | `0.75` |
| `analytics` | `10` | `1.0` |
| `rag` | `8` | `1.0` |
| `system_search` | `6` | `0.6667` |
| `safety` | `4` | `1.0` |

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
