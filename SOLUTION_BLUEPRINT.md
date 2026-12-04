# Client Solution Document: Scalable Hierarchical Agentic Tool Orchestration Platform

**Document Type:** Technical Solution Blueprint (Enterprise Financial & API Operations)  
**Target Domain:** Financial Operations, Invoicing, Disputes, Refunds, Analytics & Knowledge Automation  
**Primary Reference Implementation:** 119 Production-Shaped Tools (115 PayPal OpenAPI Endpoints + 4 Internal Platform Tools), Validated up to 1,050 Multi-Service Tools

---

## Key Principle for Client Stakeholders: Probabilistic Reasoning, Deterministic Control

Unlike traditional deterministic software, agentic AI systems rely on **probabilistic LLM reasoning** for intent understanding and parameter extraction. To make this safe for enterprise financial operations, this platform separates **probabilistic reasoning** from **deterministic governance**:

1. **Explicit Autonomy Boundaries:** Every tool carries a risk tier, RBAC permission set, and lifecycle state (`registered`, `testing`, `implemented`, `disabled`). High-risk financial writes (invoices, refunds, payouts) **always** pause for Human-in-the-Loop (HITL) approval.
2. **Deterministic Pre-Execution Guardrails:** Every action passes a 10-step Python validation, schema, domain-allowlist, and RBAC gate—never trusting prompt instructions alone.
3. **Evaluation-Gated Rollout:** Every capability progresses through **Sandbox/Mock -> Shadow Mode / Pilot -> Production Rollout**, backed by a 60-query retrieval benchmark, 9-case RAG grounding suite, and automated failure-recovery tests.

---

## 1. Executive Summary & Business Case

### Problem & Opportunity
Enterprise finance and operations teams interact with dozens of fragmented REST APIs (e.g., invoicing, payments, disputes, refunds), internal analytics databases, and operational runbooks. Manually navigating 100–1,000+ API operations or switching between dashboards slows resolution times and introduces human error. Meanwhile, naively attaching 100–1,000+ OpenAPI schemas to an LLM prompt fails in production due to:
- **Context & Cost Bloat:** 119 tools consume `~21,420` schema tokens per prompt (`~189,000` tokens at 1,050 tools) before any user query is processed.
- **Tool Selection Confusion:** Similar endpoints (e.g., create vs. search vs. template invoice APIs) cause higher argument hallucination and misrouting.
- **Compliance Risk:** Unchecked LLM tool calls can trigger unauthorized mutations, duplicate charges, or data leakage.

### Proposed Agentic Solution
We deliver a **Scalable Hierarchical Agentic Tool Orchestration Platform** that decouples **tool storage** (PostgreSQL), **6-stage hybrid dynamic discovery** (BM25 + Qdrant + RRF + Cross-Encoder), **stateful orchestration** (8-node LangGraph `StateGraph`), **multi-provider LLM routing** (Bifrost Gateway), and **deterministic guarded execution** (`UniversalToolExecutor`).

- **97.0%–99.68% Prompt Token Reduction:** Binds only `<= 7` confidence-filtered tool schemas per request (`642` tokens at 119 tools; `600` tokens at 1,050 tools).
- **Zero-Wrapper Horizontal Scaling:** New OpenAPI 3.x services (e.g., Stripe, Shopify, Salesforce, Slack) onboard via metadata import and `GenericRestExecutor` without writing per-endpoint Python wrappers.
- **Audit-Ready Financial Safety:** Built-in HITL approval gates, idempotency replay protection, parameterized SQL analytics, and redacted Langfuse v5 OpenTelemetry traces.

### Success Metrics (KPIs)

| KPI | Target / Measured Benchmark | Measurement Method |
| :--- | :--- | :--- |
| **Tool Retrieval Recall@7** | **`0.8333`** (119 tools) / **`0.80`** (1,050 tools) | 60-query curated benchmark suite |
| **Top-1 Tool Precision (`Precision@1`)** | **`0.60`** (119 & 1,050 tools) | Automated retrieval evaluation |
| **Context Token Reduction** | **`97.0%`** (119 tools) / **`99.68%`** (1,050 tools) | Dynamic Top-K vs. full-registry schema tokens |
| **Discovery Latency (Warm p50 / p95)** | **`562.8 ms / 670.9 ms`** (119) · **`493.1 ms / 623.4 ms`** (1,050) | 2x60 warm benchmark passes |
| **RAG Grounding & Citations** | **`1.0` Grounding / `1.0` Recall / `1.0` Citations** | 9-case RAGAS-aligned documentation eval |
| **Unauthorized / Live-Money Execution** | **`0%`** (Hard-blocked in deterministic code) | Guardrail & failure-recovery test suite |

---

## 2. Scope, Autonomy Levels & Use Cases

### Target Workflows
1. **Invoice Creation & Lifecycle Management (HITL-Gated Write + Read):**
   - Agent classifies intent (`CREATE_INVOICE`), discovers `paypal_create_invoice`, validates JSON schema arguments, pauses at `human_approval`, executes upon explicit approval, and verifies via `paypal_get_invoice`.
2. **Dispute Triage & Resolution Lookup (Autonomous Read):**
   - Agent discovers `paypal_list_disputes`, filters by customer/status (`OPEN`), and chains into `paypal_get_dispute` to summarize case details.
3. **Deterministic Financial Analytics & Audit Correlation (Autonomous Internal):**
   - Agent routes revenue/volume questions to `analytics_total_sales` (parameterized SQL grouped by currency `USD`, `EUR`, `GBP`) and correlates execution history via `system_search_executions`.
4. **Grounded Policy & Runbook Q&A (Autonomous RAG):**
   - Agent routes documentation questions to `rag_query_docs`, retrieving section-chunked guides from `rag_documents` with verifiable source citations.

### Autonomy Boundaries

| Autonomy Tier | Permitted Actions | Enforcement Mechanism |
| :--- | :--- | :--- |
| **Tier 1: Autonomous (No Approval Needed)** | Read-only API lookups (`GET`), parameterized SQL analytics (`analytics_total_sales`), RAG document Q&A (`rag_query_docs`), and tenant-scoped audit/tool search (`system_search_*`). | `requires_approval=False`, `risk_level="low"`, RBAC read permissions checked. |
| **Tier 2: Human-in-the-Loop (HITL Required)** | Financial mutations and sensitive writes: creating/sending invoices, issuing refunds, payouts, and state-changing `POST`/`PUT`/`PATCH`/`DELETE` operations. | LangGraph pauses at `human_approval` (`approval_status="pending"`); execution blocked (`ApprovalRequiredError`) until `approved=True`. |
| **Tier 3: Strictly Out of Scope / Hard-Blocked** | Live-money production transfers (`LivePayPalProvider`), arbitrary LLM-generated SQL, unverified `registered`/`disabled` tools, and non-allowlisted external domains. | `ProviderDisabledError`, `ExecutionBlockedError`, `ServiceProvider.validate_domain()`. |

### Assumptions & Dependencies
- **Client API Readiness:** Target services provide OpenAPI 3.x specifications and Sandbox/staging credentials (`OAuth 2.0`, `Bearer`, or `API Key`) prior to `implemented` lifecycle promotion.
- **Knowledge Base Readiness:** Client operational guides/SOPs are provided in Markdown/text for ingestion into Qdrant (`rag_documents`) with `access_scope` tags (`public` vs. `rag:admin`).
- **SME Involvement:** Client finance/security SMEs review `testing -> implemented` tool promotions and validate golden benchmark queries during Pilot.

---

## 3. Agent Architecture & Orchestration

### System Diagram

```mermaid
flowchart TD
    User["Enterprise User (Tenant + Role)"] --> UI["Next.js 14 Dashboard (9 Screens)"]
    UI --> API["FastAPI REST Layer (/api/chat, /api/tools, /api/discovery, /api/documents, /api/system-search, /api/evaluation)"]
    WH["Webhooks (/api/webhooks/paypal)"] -->|"Signature Verify + Dedup"| Celery["Celery + Redis Broker"]
    Celery -->|"Idempotent Upserts"| PG[("PostgreSQL: Registry, Financial Data, Executions, Conversations")]

    API --> LG["LangGraph 8-Node StateGraph (MemorySaver Checkpoints)"]
    LG <-->|"fast / planner / rag profiles"| Bifrost["Bifrost LLM Gateway (Groq / Ollama / OpenAI / Claude / Gemini)"]

    LG -->|"6-Stage Discovery (<=7 tools)"| Disc["Dynamic Tool Discovery (RBAC + BM25 + Qdrant + RRF + Cross-Encoder)"]
    Disc <--> PG
    Disc <--> QdrantTools[("Qdrant: tool_definitions")]

    LG -->|"10-Step Deterministic Gate"| Gate["Guardrails & Schema Validator"]
    Gate -->|"High-Risk Write"| HITL{"Human Approval?"}
    HITL -->|"Pending"| Pause["Pause & Prompt User"]
    HITL -->|"Approved / Low-Risk"| Exec["UniversalToolExecutor"]

    Exec -->|"generic_rest"| GRest["GenericRestExecutor (Domain Allowlist)"]
    Exec -->|"custom_adapter"| Adapter["Mock / Sandbox Provider (Live Disabled)"]
    Exec -->|"internal"| Internal["SQL Analytics / RAG Pipeline (rag_documents) / System Search"]

    LG -->|"Redacted OTel Traces"| LF["Langfuse v5 Observability"]
```

### Agent Design Pattern
The platform uses a **deterministic 8-node LangGraph `StateGraph`** (supervisor/router pattern with conditional edges) rather than an unconstrained open-ended ReAct loop:
1. `understand_classify` (Bifrost `fast` profile) → intent & capability/category hints.
2. `discover_rerank` → 6-stage hybrid retrieval; **conditional clarification edge** if confidence `< threshold`.
3. `plan_execution` (Bifrost `planner` profile) → selects `selected_tool_id` and JSON `tool_arguments` from only the Top-K schemas.
4. `validate_arguments` → deterministic existence, lifecycle, and JSON-schema check; **conditional validation-error edge** returns field-level errors immediately.
5. `permission_risk_check` → RBAC, tenant isolation, and risk evaluation.
6. `human_approval` → HITL pause gate for sensitive writes.
7. `execute_tool` → dispatches to `UniversalToolExecutor` (`generic_rest`, `custom_adapter`, or `internal`).
8. `generate_response` → produces grounded response/citations and emits a redacted Langfuse v5 trace.

### Model Strategy
- **Profile Separation via Bifrost Gateway (`/v1/chat/completions`):**
  - `fast`: Low-latency intent classification (`understand_classify`).
  - `planner`: Structured tool selection and JSON argument extraction (`plan_execution`).
  - `rag`: Grounded answer synthesis with inline source citations.
- **Resilience & Fallbacks:** Configured multi-provider fallback chain (e.g., Groq primary → Ollama local fallback) with virtual-key governance and zero direct provider SDK calls in application logic.

---

## 4. Knowledge, Memory & Tool Integrations

### Knowledge & RAG Pipeline
- **Dedicated Collection Isolation:** Uses Qdrant `rag_documents` strictly separated from `tool_definitions` and transactional SQL tables.
- **Indexing & Retrieval:** Section-aware Markdown chunking (`chunking.py`) → Hybrid BM25 + `BAAI/bge-small-en-v1.5` vector retrieval → `ms-marco-MiniLM-L-6-v2` Cross-Encoder reranking → Grounded generation returning `source_file`, `section_title`, `score`, and `snippet`.
- **Access Scoping:** Document-level `access_scope` filtering (`public` vs. `rag:admin`).

### Memory Management
- **Short-Term Session Context:** Typed `AgentState` persisted via LangGraph `MemorySaver` keyed by `thread_id = conversation_id`, enabling seamless pause/resume across HITL approvals and multi-turn clarifications.
- **Long-Term Operational & Audit State:** PostgreSQL stores `conversations` (`state_ref`), `tool_executions` (redacted audit trail), `sync_checkpoints`, and transactional records—never leaking cross-tenant state.

### Tool & Action Registry
- **Universal Tool Registry (PostgreSQL):** Stores `119+` tools (scalable to `1,050+` via OpenAPI 3.x `$ref`-resolving importer) with 4 lifecycle states: `registered` (blocked from execution), `testing` (sandbox/staging only), `implemented` (production-authorized), and `disabled`.
- **Permission Breakdown:**
  - **Read-Only (`GET` / `internal`):** e.g., `paypal_get_invoice`, `paypal_list_disputes`, `analytics_total_sales`, `rag_query_docs`, `system_search_executions`.
  - **Write / Mutate (`POST`/`PUT`/`PATCH`/`DELETE`):** e.g., `paypal_create_invoice`, refunds, payouts—protected by `required_permissions`, `requires_approval=True`, and idempotency keys.

---

## 5. Guardrails, Governance & Security

### Safety & Policy Guardrails
- **10-Step Pre-Execution Gate (`guardrails.py`, `validator.py`):** Verifies tool existence, `enabled=True`, lifecycle state, tenant isolation, RBAC permissions, HTTP method allowlist, path-traversal/URL-injection rejection (`..`, `://`, `@`), JSON-schema types/required fields, risk level, and HITL approval.
- **Prompt-Injection Defense:** Retrieved RAG chunks and external API payloads are treated strictly as untrusted data; `GenericRestExecutor` enforces `ServiceProvider.validate_domain()` so models can never redirect requests to arbitrary URLs.
- **Live-Money Lock:** `LivePayPalProvider` raises `ProviderDisabledError` on every method; `SandboxPayPalProvider` rejects non-sandbox URLs.

### Human-in-the-Loop (HITL) Escalation
- **Triggers:** High-risk financial writes (`requires_approval=True`) pause execution (`ApprovalRequiredError` / `approval_status="pending"`), while low-confidence discovery (`< confidence_threshold`) triggers a clarification prompt instead of guessing.
- **Idempotency & Retry Safety:** Duplicate `idempotency_key` replays return cached `SUCCESS` results without double-executing; `GenericRestExecutor` attaches `PayPal-Request-Id` / `Idempotency-Key` and handles HTTP `429 Retry-After` with bounded backoff.

### Security & Compliance
- **Inherited RBAC & Tenant Isolation:** Every discovery query, tool execution, RAG search, and system-search audit query filters by the caller's `tenant_id` and `permissions`.
- **PII & Secret Redaction:** `redact_payload()` masks `api_key`, `token`, `secret`, `password`, and `Bearer` headers as `***REDACTED***` before persisting to PostgreSQL or exporting to Langfuse.
- **Zero-Retention Option:** Bifrost supports routing sensitive workloads to local/private models (e.g., Ollama) or enterprise zero-data-retention endpoints.

---

## 6. Evaluation, Testing & Observability

### Evaluation Framework
- **Golden Retrieval Benchmark (`data/benchmarks/benchmark_queries.json`):** 60 curated queries across 8 categories (`invoices`, `disputes`, `refunds`, `transactions`, `analytics`, `rag`, `system_search`, `safety`), measuring `Recall@7`, `Precision@1/@3/@7`, `Oracle Precision@7 Ceiling` (`0.1524`), `MRR`, `NDCG@7`, and token reduction across **119 tools** and **1,050 tools**.
- **Expanded RAG Evaluation:** 9-case RAGAS-aligned suite measuring `answer_grounding` (`1.0`), `context_recall` (`1.0`), and `citation_correctness` (`1.0`).
- **Automated Reliability & Recovery Tests:** End-to-end `pytest` suite (`tests/test_health.py` through `tests/test_phase9_workflows_scale.py`) validating chained multi-step financial workflows, RBAC denial recovery, schema validation recovery, and idempotency replay.

### Observability & Tracing
- **Langfuse v5 + OpenTelemetry:** Captures nested `AGENT`, `GENERATION`, `RETRIEVER`, `GUARDRAIL`, and `TOOL` spans grouped by `session_id = conversation_id`, tracking per-step latency and token/cost usage with automated secret masking.
- **Enterprise Dashboard (9 Screens):** Next.js UI provides live **Overview**, **Agent Chat**, **Tool Registry**, **Discovery Visualizer**, **Execution Monitor**, **PayPal Data Explorer**, **RAG Docs**, **System Search**, and **Evaluation** views.

---

## 7. Delivery Roadmap, Commercials & Handover

### Phased Rollout

```mermaid
flowchart LR
    P1["Phase 1: Discovery & Eval Setup\n(OpenAPI Import, RBAC, 60-Query Baseline)"] --> P2["Phase 2: Prototype / Sandbox\n(Mock + PayPal Sandbox, HITL & Guardrails)"]
    P2 --> P3["Phase 3: Shadow Mode / Pilot\n(Read-Only + HITL Writes, Drift & Latency Monitoring)"]
    P3 --> P4["Phase 4: Production Rollout\n(Staged Lifecycle Promotion: testing -> implemented)"]
```

1. **Phase 1 — Discovery & Eval Setup:** Import client OpenAPI 3.x specs (`registered` state), ingest client SOPs into `rag_documents`, and establish golden retrieval + RAG evaluation baselines.
2. **Phase 2 — Prototype / Sandbox:** Enable `testing` tools against client Sandbox environments, configure Bifrost model profiles, and verify HITL + guardrail failure-recovery tests.
3. **Phase 3 — Shadow Mode / Pilot:** Run the agent alongside human operators (autonomous Tier-1 reads; mandatory Tier-2 HITL approvals for writes), monitoring Langfuse traces, `p95` latency, and escalation rates.
4. **Phase 4 — Production Rollout:** Promote validated endpoints from `testing` to `implemented`, enable alerting on drift/429s/validation spikes, and hand over runbooks.

### Cost & Resource Drivers (Blueprint Estimates)
- **Implementation Effort:** Core orchestration, discovery, guardrails, and dashboard are already built; client onboarding effort scales primarily with OpenAPI spec cleanup, Sandbox/SSO integration, and custom `custom_adapter` rules if required beyond `GenericRestExecutor`.
- **LLM Consumption Savings:** Dynamic Top-K discovery reduces prompt schema overhead by **`97.0%–99.68%`** (`~21,420 -> 642` tokens at 119 tools; `~189,000 -> 600` tokens at 1,050 tools), keeping per-turn LLM costs predictable as the tool catalog grows.
- **Infrastructure Footprint:** Containerized FastAPI + Next.js + PostgreSQL 16 + Qdrant + Redis/Celery + Bifrost (Docker Compose / Kubernetes manifests included in `deployment/`).

### Roles & Responsibilities (RACI)

| Activity | Delivery Team | Client Engineering | Client Security | Client Business / Ops |
| :--- | :---: | :---: | :---: | :---: |
| OpenAPI Spec & Sandbox Access | C | **R / A** | C | I |
| Discovery Tuning, LangGraph & Guardrails | **R / A** | C | C | I |
| RBAC Policy, Domain Allowlists & Secret Governance | R | C | **A** | I |
| Golden Dataset & Pilot HITL Sign-Off | R | C | I | **A** |
| Production Monitoring & Lifecycle Promotion | C | **R** | C | **A** |

*(R = Responsible, A = Accountable, C = Consulted, I = Informed)*
