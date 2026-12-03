"""BM25 keyword retrieval index using rank_bm25."""

import re
from typing import Any

from rank_bm25 import BM25Okapi

TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokenizer splitting camelCase/snake_case/paths."""
    spaced = re.sub(r"([a-z])([A-Z])", r"\1 \2", text)
    return TOKEN_RE.findall(spaced.lower())


class BM25Index:
    """In-memory BM25Okapi index over arbitrary document dicts."""

    def __init__(self) -> None:
        self._docs: list[dict[str, Any]] = []
        self._bm25: BM25Okapi | None = None

    def build(self, documents: list[dict[str, Any]], text_key: str = "search_text") -> None:
        """Build BM25 index from documents."""
        self._docs = documents
        if not documents:
            self._bm25 = None
            return
        corpus = [tokenize(str(doc.get(text_key, ""))) for doc in documents]
        self._bm25 = BM25Okapi(corpus)

    def search(
        self,
        query: str,
        *,
        top_k: int = 20,
        allowed_ids: set[str] | None = None,
        id_key: str = "id",
    ) -> list[dict[str, Any]]:
        """Return top-K documents with normalized [0, 1] BM25 scores."""
        if not self._bm25 or not self._docs:
            return []

        tokens = tokenize(query)
        if not tokens:
            return []

        raw_scores = self._bm25.get_scores(tokens)
        max_score = float(max(raw_scores)) if len(raw_scores) > 0 else 0.0

        scored: list[tuple[float, dict[str, Any]]] = []
        for idx, doc in enumerate(self._docs):
            doc_id = str(doc.get(id_key, ""))
            if allowed_ids is not None and doc_id not in allowed_ids:
                continue
            raw = float(raw_scores[idx])
            if raw <= 0:
                continue
            norm = raw / max_score if max_score > 0 else 0.0
            scored.append((norm, doc))

        scored.sort(key=lambda x: x[0], reverse=True)
        return [
            {**doc, "bm25_score": round(score, 4)}
            for score, doc in scored[:top_k]
        ]

