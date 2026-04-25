"""Local embedder via sentence-transformers (Apple Silicon / MPS friendly).

Default model: ``BAAI/bge-small-en-v1.5`` — 384-dim, ~90 MB on disk, one of
the best-quality open embedding models *per parameter*. Ideal for demos on
an M-series MacBook: it runs entirely on-device, needs no network, and
uses Metal (MPS) acceleration when available.

Why this model for the AgentCamp demo:

* Small enough to fit comfortably alongside a 7B coder LLM in 24 GB RAM.
* Normalized embeddings out of the box → cosine similarity just works.
* Consistently strong on MTEB code/retrieval benchmarks for its size.

First-run behavior:
    sentence-transformers will download weights from HuggingFace Hub to
    ``~/.cache/huggingface`` (~90 MB). Subsequent runs are offline.
"""
from __future__ import annotations

from typing import Sequence


class LocalEmbedder:
    """Drop-in replacement for BedrockEmbedder / StubEmbedder.

    Honors the ``Embedder`` Protocol from ``base.py``.
    """

    # bge-small-en-v1.5 is 384-dim.
    dim: int = 384
    model_id: str = "BAAI/bge-small-en-v1.5"

    def __init__(self, model_id: str | None = None, device: str | None = None) -> None:
        # Import lazily so the stub/bedrock paths don't pay the torch import cost.
        from sentence_transformers import SentenceTransformer
        import torch

        if model_id:
            self.model_id = model_id

        if device is None:
            if torch.backends.mps.is_available():
                device = "mps"          # Apple Silicon (M1/M2/M3)
            elif torch.cuda.is_available():
                device = "cuda"
            else:
                device = "cpu"
        self.device = device

        self._model = SentenceTransformer(self.model_id, device=device)

        # Update dim from the loaded model in case a custom model_id was passed.
        # sentence-transformers >=3.x renamed `get_sentence_embedding_dimension`
        # to `get_embedding_dimension`; support both to avoid a FutureWarning.
        try:
            if hasattr(self._model, "get_embedding_dimension"):
                d = self._model.get_embedding_dimension()
            else:
                d = self._model.get_sentence_embedding_dimension()
            if d:
                self.dim = int(d)
        except Exception:
            # Safe fallback to class default.
            pass

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = self._model.encode(
            list(texts),
            normalize_embeddings=True,   # unit-norm → cosine == dot product
            show_progress_bar=False,
            convert_to_numpy=True,
            batch_size=32,
        )
        return vectors.tolist()

    def embed_one(self, text: str) -> list[float]:
        return self.embed([text])[0]
