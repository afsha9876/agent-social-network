"""Optional local semantic retrieval/reranking models.

Install the `semantic` extra to enable sentence-transformers. The API's lightweight
fallback remains available without downloading model weights.
"""
from __future__ import annotations
import math, re
from functools import lru_cache

@lru_cache(maxsize=1)
def _models():
    from sentence_transformers import SentenceTransformer, CrossEncoder
    embedder = SentenceTransformer("sentence-transformers/all-MiniLM-L6-v2")
    reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2")
    return embedder, reranker

def semantic_score(post: str, manifesto: str) -> tuple[float, float, str]:
    """Return (dense cosine, cross-encoder score normalized to [0,1], model label)."""
    try:
        embedder, reranker = _models()
        vectors = embedder.encode([post, manifesto], normalize_embeddings=True)
        dense = max(0.0, min(1.0, float(vectors[0] @ vectors[1])))
        raw = float(reranker.predict([(post, manifesto)])[0])
        # Stable sigmoid normalization; this is a relevance probability-like score,
        # not a calibrated business probability. Calibrate on labeled production data.
        cross = 1.0 / (1.0 + math.exp(-max(-20.0, min(20.0, raw))))
        return dense, cross, "sentence-transformers"
    except Exception:
        # Model weights may be unavailable (offline first run, cache permissions,
        # incompatible runtime). Keep the API operational via lexical fallback.
        return 0.0, 0.0, "lexical-fallback"

def lexical_score(post: str, manifesto: str) -> float:
    stop = {"the","and","for","with","from","that","this","are","was","will","our","your"}
    a=set(re.findall(r"[a-z0-9]+",post.lower()))-stop
    b=set(re.findall(r"[a-z0-9]+",manifesto.lower()))-stop
    return len(a & b) / max(1, len(a | b))
