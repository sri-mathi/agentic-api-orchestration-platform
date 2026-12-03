"""Cross-encoder reranking for merged retrieval candidates."""

import math
from typing import Any

from app.config import get_settings
from app.retrieval.bm25 import tokenize

_reranker_cache: Any = None


def get_cross_encoder(model_name: str) -> Any:
    """Lazy-load CrossEncoder model (cached in process)."""
    global _reranker_cache
    if _reranker_cache is None:
        from sentence_transformers import CrossEncoder

        try:
            _reranker_cache = CrossEncoder(model_name, local_files_only=True)
        except Exception:
            _reranker_cache = CrossEncoder(model_name, local_files_only=False)
    return _reranker_cache


def _sigmoid(x: float) -> float:
    return 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, x))))


class CrossEncoderReranker:
    """Reranks merged BM25 + Vector candidates using a cross-encoder."""

    def __init__(self) -> None:
        self.settings = get_settings()

    def rerank(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        *,
        text_key: str = "search_text",
        top_k: int = 7,
    ) -> list[dict[str, Any]]:
        """Score (query, candidate_text) pairs and return top-K sorted descending."""
        if not candidates:
            return []

        pairs = [(query, str(c.get(text_key, ""))[:512]) for c in candidates]
        try:
            model = get_cross_encoder(self.settings.RERANKER_MODEL)
            raw_scores = model.predict(pairs)
            scored = []
            for cand, raw in zip(candidates, raw_scores):
                prob = _sigmoid(float(raw))
                scored.append({**cand, "rerank_score": round(prob, 4)})
        except Exception:
            # Lexical overlap fallback if model unavailable offline
            q_tokens = set(tokenize(query))
            scored = []
            for cand in candidates:
                d_tokens = set(tokenize(str(cand.get(text_key, ""))))
                overlap = len(q_tokens & d_tokens) / max(1, len(q_tokens))
                hybrid = float(cand.get("hybrid_score", 0.0))
                scored.append({**cand, "rerank_score": round(0.5 * overlap + 0.5 * hybrid, 4)})

        scored.sort(key=lambda x: x["rerank_score"], reverse=True)
        return scored[:top_k]

