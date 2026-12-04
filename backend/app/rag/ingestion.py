"""RAG document ingestion into dedicated BM25 and Qdrant rag_documents indexes."""

from pathlib import Path
from typing import Any

from app.config import get_settings
from app.rag.chunking import chunk_markdown
from app.retrieval.bm25 import BM25Index
from app.retrieval.vector_search import VectorSearchIndex


class RagDocumentStore:
    """Manages ingested RAG chunks separately from tool_definitions."""

    def __init__(self) -> None:
        self.settings = get_settings()
        self.bm25 = BM25Index()
        self.vector = VectorSearchIndex(collection_name=self.settings.QDRANT_RAG_COLLECTION)
        self._chunks: dict[str, dict[str, Any]] = {}
        self._documents_meta: dict[str, dict[str, Any]] = {}
        self._loaded_default = False

    def ingest_text(
        self,
        *,
        doc_id: str,
        title: str,
        content: str,
        source_file: str,
        access_scope: str = "public",
        rebuild_index: bool = True,
    ) -> dict[str, Any]:
        """Chunk and store a document with access_scope metadata."""
        # Remove old chunks for this doc_id if re-ingesting
        self._chunks = {k: v for k, v in self._chunks.items() if v["doc_id"] != doc_id}
        new_chunks = chunk_markdown(
            content,
            doc_id=doc_id,
            source_file=source_file,
            access_scope=access_scope,
        )
        for ch in new_chunks:
            self._chunks[ch["chunk_id"]] = ch

        self._documents_meta[doc_id] = {
            "doc_id": doc_id,
            "title": title,
            "source_file": source_file,
            "access_scope": access_scope,
            "chunk_count": len(new_chunks),
        }
        if rebuild_index:
            self.rebuild_indexes()
        return self._documents_meta[doc_id]

    def ingest_directory(self, docs_dir: Path | None = None) -> dict[str, Any]:
        """Ingest all markdown/text files from data/paypal_docs."""
        target_dir = docs_dir or (Path(__file__).resolve().parents[3] / "data" / "paypal_docs")
        ingested: list[dict[str, Any]] = []
        if target_dir.exists():
            for path in sorted(target_dir.glob("*.md")):
                text = path.read_text(encoding="utf-8")
                meta = self.ingest_text(
                    doc_id=path.stem,
                    title=path.stem.replace("_", " ").title(),
                    content=text,
                    source_file=path.name,
                    access_scope="public",
                    rebuild_index=False,
                )
                ingested.append(meta)
        self.rebuild_indexes()
        self._loaded_default = True
        return {"documents": ingested, "total_chunks": len(self._chunks)}

    def ensure_loaded(self) -> None:
        if not self._loaded_default and not self._chunks:
            self.ingest_directory()

    def rebuild_indexes(self) -> int:
        all_chunks = list(self._chunks.values())
        self.bm25.build(all_chunks, text_key="text")
        self.vector.rebuild(all_chunks, text_key="text", id_key="chunk_id")
        return len(all_chunks)

    def get_allowed_chunk_ids(self, permissions: list[str] | None) -> set[str]:
        """Enforce document-level access control based on caller permissions."""
        perms = set(permissions or [])
        allow_all = "*" in perms or "rag:admin" in perms
        allowed: set[str] = set()
        for cid, chunk in self._chunks.items():
            scope = chunk.get("access_scope", "public")
            if scope == "public" or allow_all or f"rag:{scope}" in perms:
                allowed.add(cid)
        return allowed

    def list_documents(self) -> list[dict[str, Any]]:
        self.ensure_loaded()
        return list(self._documents_meta.values())

