"""Vector semantic search backed by SentenceTransformers and Qdrant."""

import hashlib
from typing import Any
from uuid import NAMESPACE_URL, uuid5

import numpy as np
from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from app.config import get_settings

_embedding_model_cache: Any = None


def get_embedding_model(model_name: str) -> Any:
    """Lazy-load SentenceTransformer embedding model (cached in process)."""
    global _embedding_model_cache
    if _embedding_model_cache is None:
        from sentence_transformers import SentenceTransformer

        try:
            _embedding_model_cache = SentenceTransformer(model_name, local_files_only=True)
        except Exception:
            _embedding_model_cache = SentenceTransformer(model_name, local_files_only=False)
    return _embedding_model_cache


class VectorSearchIndex:
    """Manages a dedicated Qdrant collection (or in-memory Qdrant) for semantic search."""

    def __init__(self, collection_name: str) -> None:
        self.settings = get_settings()
        self.collection_name = collection_name
        self._client: QdrantClient | None = None
        self._dim: int | None = None

    def _get_client(self) -> QdrantClient:
        if self._client is None:
            if self.settings.VECTOR_STORE_BACKEND == "qdrant":
                self._client = QdrantClient(
                    host=self.settings.QDRANT_HOST,
                    port=self.settings.QDRANT_PORT,
                    api_key=self.settings.QDRANT_API_KEY or None,
                    timeout=5.0,
                )
            else:
                self._client = QdrantClient(":memory:")
        return self._client

    def _embed(self, texts: list[str]) -> list[list[float]]:
        """Embed texts using SentenceTransformer with normalized vectors."""
        try:
            model = get_embedding_model(self.settings.EMBEDDING_MODEL)
            vectors = model.encode(texts, normalize_embeddings=True, show_progress_bar=False)
            self._dim = len(vectors[0]) if len(vectors) > 0 else 384
            return [v.tolist() for v in vectors]
        except Exception:
            # Deterministic fallback if model cannot be loaded offline
            dim = 384
            self._dim = dim
            out = []
            for t in texts:
                vec = np.zeros(dim, dtype=np.float32)
                for word in t.lower().split():
                    idx = int(hashlib.md5(word.encode()).hexdigest(), 16) % dim
                    vec[idx] += 1.0
                norm = np.linalg.norm(vec)
                out.append((vec / norm if norm > 0 else vec).tolist())
            return out

    def rebuild(self, documents: list[dict[str, Any]], text_key: str = "search_text", id_key: str = "id") -> int:
        """Recreate the Qdrant collection and upsert embedded documents."""
        if not documents:
            return 0
        texts = [str(doc.get(text_key, "")) for doc in documents]
        vectors = self._embed(texts)
        dim = len(vectors[0])
        client = self._get_client()

        if client.collection_exists(self.collection_name):
            client.delete_collection(self.collection_name)
        client.create_collection(
            collection_name=self.collection_name,
            vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
        )

        points = [
            PointStruct(
                id=str(uuid5(NAMESPACE_URL, str(doc[id_key]))),
                vector=vec,
                payload={**doc, "_doc_id": str(doc[id_key])},
            )
            for doc, vec in zip(documents, vectors)
        ]
        client.upsert(collection_name=self.collection_name, points=points)
        return len(points)

    def search(
        self,
        query: str,
        *,
        top_k: int = 20,
        allowed_ids: set[str] | None = None,
    ) -> list[dict[str, Any]]:
        """Run semantic vector search and return scored candidates."""
        client = self._get_client()
        if not client.collection_exists(self.collection_name):
            return []

        query_vec = self._embed([query])[0]
        # Fetch slightly more if post-filtering by allowed_ids
        fetch_limit = top_k * 3 if allowed_ids is not None else top_k
        hits = client.query_points(
            collection_name=self.collection_name,
            query=query_vec,
            limit=fetch_limit,
        ).points

        results: list[dict[str, Any]] = []
        for hit in hits:
            payload = dict(hit.payload or {})
            doc_id = str(payload.pop("_doc_id", ""))
            if allowed_ids is not None and doc_id not in allowed_ids:
                continue
            score = max(0.0, min(1.0, float(hit.score)))
            results.append({**payload, "vector_score": round(score, 4)})
            if len(results) >= top_k:
                break
        return results

