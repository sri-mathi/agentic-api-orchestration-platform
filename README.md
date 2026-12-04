# Agentic Tool Orchestration Platform

A scalable hierarchical agentic platform for **100–1,000+ enterprise API tool definitions**, demonstrated through **PayPal** (Mock + Sandbox), with **Dynamic Tool Discovery**, **LangGraph orchestration**, **Bifrost LLM Gateway**, **Independent RAG Pipeline**, **System Search**, **Langfuse v5 OpenTelemetry tracing**, **60-query Benchmark + RAGAS evaluation**, **Next.js Enterprise Dashboard**, and **Docker / Kubernetes deployment**.

---

## Architecture Overview

![Enterprise Architecture](docs/architecture.png)

---

## Quick Start (Local Development)

### 1. Environment Variables
Copy `.env.example` to `.env` (or `backend/.env`) and fill in your credentials as needed:
- `PAYPAL_ENV`: `MOCK` (default, uses 12,300 synthetic PostgreSQL records) or `PAYPAL_SANDBOX` (uses `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET`, `PAYPAL_WEBHOOK_ID`). Live-money operations are permanently disabled.
- `BIFROST_BASE_URL`: `http://localhost:8080/v1` (with `GROQ_API_KEY`, `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, or local `ollama`).
- `LANGFUSE_ENABLED`: `true` / `false` (`LANGFUSE_PUBLIC_KEY`, `LANGFUSE_SECRET_KEY`, `LANGFUSE_HOST`).

### 2. Backend Setup
```bash
cd backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Apply PostgreSQL migrations
alembic upgrade head

# Seed 12,300 synthetic records (500 customers, 1k invoices, 10k txns, 500 payments, 100 disputes, 200 refunds)
PYTHONPATH=. python scripts/seed_synthetic_data.py

# Import 115 genuine PayPal OpenAPI endpoints + 4 internal platform tools
PYTHONPATH=. python scripts/import_paypal_collection.py

# Start FastAPI
PAYPAL_ENV=MOCK HF_HUB_OFFLINE=1 uvicorn app.main:app --host 0.0.0.0 --port 8090
```

### 3. Frontend Dashboard (9 Connected Screens)
```bash
cd frontend
npm install
NEXT_PUBLIC_API_BASE_URL=http://localhost:8090 npm run dev
```
Open `http://localhost:3000` for **Overview**, **Agent Chat**, **Tool Registry**, **Discovery Visualizer**, **Execution Monitor**, **PayPal Data Explorer**, **RAG Docs**, **System Search**, and **Evaluation**.

### 4. Docker Compose & Kubernetes
- **Docker Compose:** `cp .env.example .env && docker-compose up --build`
- **Kubernetes:** `kubectl apply -f deployment/kubernetes/` (replace placeholders in `configmap-secret.yaml` first).

---

## Running Tests
```bash
cd backend
PAYPAL_ENV=MOCK HF_HUB_OFFLINE=1 ./.venv/bin/pytest tests/ -v
```

---

## Measured Benchmark Results (60 Curated Queries)

Full reproducible results and architecture docs are in [EVALUATION_REPORT.md](EVALUATION_REPORT.md), [SOLUTION_ARCHITECTURE.md](SOLUTION_ARCHITECTURE.md), and [SOLUTION_BLUEPRINT.md](SOLUTION_BLUEPRINT.md).

| Metric | 119 Tools (PayPal + Internal) | 1,050 Tools (Multi-Service Scale) |
| :--- | :--- | :--- |
| **Recall@7** | `0.8333` | `0.8` |
| **Precision@1 / @3** | `0.6` / `0.475` | `0.6` / `0.4694` |
| **Shortlist Precision (confidence-pruned)** | `0.4305` (`avg K=3.57`) | `0.4295` (`avg K=3.33`) |
| **Unpruned K=7 Oracle Ceiling** | `0.1524` | `0.1524` |
| **MRR / NDCG@7** | `0.6833` / `0.7075` | `0.6736` / `0.692` |
| **Warm Latency (p50 / p95)** | `562.82 ms` / `670.93 ms` | `493.05 ms` / `623.42 ms` |
| **10x Concurrent Throughput** | `—` | **`2.12 req/s`** |
| **Context Token Reduction** | **`97.0%`** (`21,420` → `642` tokens) | **`99.68%`** (`189,000` → `600` tokens) |

- **Expanded RAG Quality (`ragas`, 9 cases):** `answer_grounding: 1.0`, `context_recall: 1.0`, `citation_correctness: 1.0`
- **Reproduce Benchmark & Report:**
  ```bash
  cd backend
  PYTHONPATH=. PAYPAL_ENV=MOCK HF_HUB_OFFLINE=1 ./.venv/bin/python scripts/run_scalability_benchmark.py
  ```

---

## Known Limitations
- Live-money PayPal operations (`LivePayPalProvider`) are intentionally disabled.
- RAG document uploads are indexed in-process + Qdrant (`rag_documents`); `data/paypal_docs/` auto-loads on startup.
- Docker Compose and Kubernetes manifests are validated structurally; local verification used native PostgreSQL 16, Redis 7, Bifrost, and Langfuse Cloud.

