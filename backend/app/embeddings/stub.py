"""Stub embedder: deterministic, network-free, good enough for dev & tests.

Uses a hash-of-token bag-of-words projection. Not semantically meaningful,
but *consistent*: identical inputs produce identical vectors, and similar
token overlaps produce higher cosine similarity. Perfect for Day 1-2 work
before AWS creds are wired in.
"""
from __future__ import annotations

import hashlib
import math
import re
from typing import Sequence

_TOKEN_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


class StubEmbedder:
    dim: int = 256
    model_id: str = "stub-hash-v1"

    def __init__(self, dim: int = 256) -> None:
        self.dim = dim

    def _vectorize(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        tokens = _TOKEN_RE.findall(text.lower())
        if not tokens:
            return vec
        for tok in tokens:
            h = hashlib.md5(tok.encode("utf-8")).digest()
            # Use two bytes to get an index, one for sign
            idx = int.from_bytes(h[:2], "big") % self.dim
            sign = 1.0 if (h[2] & 1) else -1.0
            vec[idx] += sign
        # L2 normalize for cosine compatibility
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._vectorize(t) for t in texts]

    def embed_one(self, text: str) -> list[float]:
        return self._vectorize(text)
