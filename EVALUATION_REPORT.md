# Reproducible Evaluation & Scalability Report

**Generated:** 2026-12-04T13:08:08.111273+00:00  
**Benchmark Suite:** `data/benchmarks/benchmark_queries.json` (60 curated queries)  
**Top-K Bound to LLM:** `K = 7`

---

## 1. Retrieval & Token-Reduction Comparison (119 Tools vs. 1,050 Tools)

| Metric | 119 Tools (PayPal + Internal) | 1,050 Tools (Multi-Service Scale) |
| :--- | :--- | :--- |
| **Recall@7** | `0.8333` | `0.8333` |
| **Intent-Routed Recall@7** | `0.75` | `—` |
| **Precision@7** | `0.4305` | `0.1238` |
| **MRR** | `0.6833` | `0.6819` |
| **NDCG@7** | `0.7075` | `0.7097` |
| **Avg Discovery Latency** | `607.72 ms` | `539.18 ms` |
| **Baseline Prompt Schema Tokens** | `21,420` | `189,000` |
| **Dynamic Top-K Schema Tokens** | `642` | `1,260` |
| **Context Token Reduction** | **`97.0%`** | **`99.33%`** |

---

## 2. Recall@7 by Category (119-Tool Registry)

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

## 3. RAG Quality Metrics (`ragas` + Grounding)

| Metric | Measured Score |
| :--- | :--- |
| **Cases Evaluated** | `3` |
| **Answer Grounding** | `1.0` |
| **Context Recall** | `1.0` |
| **Citation Correctness** | `1.0` |
| **RAGAS Framework Imported** | `True` |

---

## 4. Reproduce This Report
```bash
cd backend
PYTHONPATH=. PAYPAL_ENV=MOCK HF_HUB_OFFLINE=1 ./.venv/bin/python scripts/run_scalability_benchmark.py
```
