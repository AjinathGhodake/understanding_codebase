"""Embedding provider interface + factory.

The factory honors ``PROVIDER_MODE`` from config:
  - "stub"    -> deterministic hash-based embedder (no network, free)
  - "local"   -> sentence-transformers on MPS/CPU (BAAI/bge-small-en-v1.5)
  - "bedrock" -> real Amazon Titan Embed v2 via boto3
"""
from __future__ import annotations

from functools import lru_cache
from typing import Protocol, Sequence

from ..config import settings


class Embedder(Protocol):
    dim: int
    model_id: str

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        ...

    def embed_one(self, text: str) -> list[float]:
        ...


def _build_embedder(mode: str) -> Embedder:
    if mode == "stub":
        from .stub import StubEmbedder
        return StubEmbedder()
    if mode == "local":
        from .local import LocalEmbedder
        return LocalEmbedder(model_id=settings.local_embed_model)
    if mode == "bedrock":
        from .bedrock import BedrockEmbedder
        return BedrockEmbedder()
    raise ValueError(
        f"Unknown PROVIDER_MODE={mode!r}. Use one of: stub, local, bedrock."
    )


@lru_cache(maxsize=4)
def _cached_embedder(mode: str) -> Embedder:
    """Process-wide singleton per provider mode.

    Loading SentenceTransformer weights takes ~1s and ~200 MB of RAM — we
    must not pay that cost on every /api/query call. This cache makes the
    embedder a true singleton within a uvicorn worker.
    """
    return _build_embedder(mode)


def get_embedder() -> Embedder:
    return _cached_embedder(settings.provider_mode)


def reset_embedder_cache() -> None:
    """Drop the cached instance (used by tests / CLI re-init)."""
    _cached_embedder.cache_clear()
