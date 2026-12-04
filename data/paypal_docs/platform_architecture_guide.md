# Datazoic Agentic Platform Architecture & Guardrails

## Dynamic Tool Discovery
Instead of attaching 100-1,000+ OpenAPI tool definitions to every LLM prompt, the platform uses a 6-stage discovery pipeline:
1. PostgreSQL metadata & RBAC filtering (`enabled`, `tenant_scope`, `required_permissions`).
2. BM25 keyword retrieval (`rank_bm25`) over names, endpoints, and parameters.
3. Vector semantic search (`BAAI/bge-small-en-v1.5` + Qdrant `tool_definitions`).
4. Candidate merge and deduplication.
5. Cross-encoder reranking (`cross-encoder/ms-marco-MiniLM-L-6-v2`).
6. Top-K selection with confidence-threshold fallback.

## Bifrost LLM Gateway & LangGraph
All LLM calls route through the centralized Bifrost gateway (`/v1/chat/completions`) using logical profiles (`fast`, `planner`, `rag`) and configured fallback models. LangGraph manages typed state, conditional routing, validation, human-in-the-loop approval, and checkpointing.

## Financial Analytics & Security
Financial totals (such as previous month sales volume) are computed strictly via parameterized PostgreSQL SQL grouped by currency. Arbitrary LLM-generated SQL is prohibited, and all execution logs redact secrets and tokens.

