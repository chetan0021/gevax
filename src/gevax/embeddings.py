"""Free, local CPU embeddings backed by Qdrant FastEmbed and ONNX Runtime."""

from __future__ import annotations

import math
from functools import lru_cache
from typing import Protocol

# This compact multilingual model supports cross-language queries (for example,
# an English policy searched with Hinglish). Existing chunks made with the old
# English-only model must be reindexed before retrieval can use them.
MODEL_NAME = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
EXPECTED_DIMENSIONS = 384


class EmbeddingError(RuntimeError):
    """Local embedding model is unavailable or returned an invalid vector."""


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


@lru_cache(maxsize=1)
def _load_model():
    try:
        from fastembed import TextEmbedding
    except ImportError:
        raise EmbeddingError(
            "Local embeddings are unavailable. Install the project dependencies first."
        ) from None
    try:
        return TextEmbedding(model_name=MODEL_NAME)
    except Exception:  # noqa: BLE001 - runtime/download details must not leak to callers
        # The first load may need a one-time model download. Do not echo provider
        # paths or document content through error responses or logs.
        raise EmbeddingError(
            "The local embedding model could not be loaded. Check model-cache space and network access, then retry."
        ) from None


class FastEmbedder:
    """Create validated multilingual 384-dimensional vectors locally."""

    model_name = MODEL_NAME
    dimensions = EXPECTED_DIMENSIONS

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        try:
            raw_vectors = _load_model().embed(texts, batch_size=32)
            vectors = [
                [float(value) for value in vector.tolist()]
                if hasattr(vector, "tolist")
                else [float(value) for value in vector]
                for vector in raw_vectors
            ]
        except EmbeddingError:
            raise
        except Exception:  # noqa: BLE001 - model-specific exceptions are sanitized below
            raise EmbeddingError("The local embedding model could not process this text.") from None
        if len(vectors) != len(texts) or any(
            len(vector) != EXPECTED_DIMENSIONS
            or not all(math.isfinite(value) for value in vector)
            for vector in vectors
        ):
            raise EmbeddingError("The local embedding model returned an invalid vector.")
        return vectors
