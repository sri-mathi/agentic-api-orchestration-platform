"""FastAPI router for Independent RAG Pipeline (document ingestion & grounded Q&A)."""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.rag.pipeline import get_rag_service

router = APIRouter(prefix="/api/documents", tags=["rag-documents"])


class DocumentIngestRequest(BaseModel):
    """Upload or ingest a markdown/text document into the RAG store."""

    doc_id: str = Field(..., min_length=2, max_length=128)
    title: str = Field(..., min_length=2, max_length=255)
    content: str = Field(..., min_length=10)
    source_file: str = "uploaded.md"
    access_scope: str = "public"


class RagQueryRequest(BaseModel):
    """Query the RAG documentation knowledge base."""

    query: str = Field(..., min_length=2)
    permissions: list[str] = Field(default_factory=lambda: ["rag:read"])
    top_k: int = Field(default=4, ge=1, le=10)


@router.get("")
async def list_documents() -> dict[str, Any]:
    """List indexed RAG documents and chunk counts."""
    rag = get_rag_service()
    docs = rag.store.list_documents()
    return {"documents": docs, "total_documents": len(docs)}


@router.post("/ingest")
async def ingest_document(body: DocumentIngestRequest) -> dict[str, Any]:
    """Chunk and index a document into the dedicated RAG collection."""
    rag = get_rag_service()
    rag.store.ensure_loaded()
    meta = rag.store.ingest_text(
        doc_id=body.doc_id,
        title=body.title,
        content=body.content,
        source_file=body.source_file,
        access_scope=body.access_scope,
        rebuild_index=True,
    )
    return {"status": "ingested", "document": meta}


@router.post("/reindex")
async def reindex_default_docs() -> dict[str, Any]:
    """Reload and reindex all markdown files from data/paypal_docs/."""
    rag = get_rag_service()
    summary = rag.store.ingest_directory()
    return {"status": "reindexed", **summary}


@router.post("/query")
async def query_documents(body: RagQueryRequest) -> dict[str, Any]:
    """Answer a documentation question with hybrid retrieval, reranking, and citations."""
    rag = get_rag_service()
    return await rag.query(
        body.query,
        permissions=body.permissions,
        top_k=body.top_k,
    )

