"""ChromaDB wrapper.

We pass embeddings in explicitly rather than letting Chroma call an
embedding function, so the provider swap (stub <-> Bedrock) is visible
and testable at a single layer.

For production we'd swap this for Postgres+pgvector to join with AST
metadata in one query -- call that out in Segment 7 of the talk.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterable, Sequence

from ..chunking import Chunk
from ..config import settings


# ChromaDB's Rust bindings enforce a per-call batch cap. Different versions
# have landed on different numbers (often 5461, sometimes lower). We stay
# well under any of those to avoid surprises when the dep is bumped.
_MAX_UPSERT_BATCH = 5000


class ChromaStore:
    def __init__(
        self,
        path: str | Path | None = None,
        collection_name: str | None = None,
    ) -> None:
        import chromadb
        self._path = Path(path or settings.chroma_path)
        self._path.mkdir(parents=True, exist_ok=True)
        self._client = chromadb.PersistentClient(path=str(self._path))
        self._collection_name = collection_name or settings.collection_name
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    # ---- writes ----

    def upsert_chunks(
        self, chunks: Sequence[Chunk], embeddings: Sequence[Sequence[float]]
    ) -> int:
        """Upsert chunks into Chroma, batched to stay under the backend's
        per-call limit (see ``_MAX_UPSERT_BATCH``).

        Larger codebases (e.g. LangChain's ~14k chunks) will blow past
        Chroma's default batch cap in a single call, so we slice the
        payload into equal-size windows and upsert each in turn.
        """
        if len(chunks) != len(embeddings):
            raise ValueError("chunks and embeddings length mismatch")
        if not chunks:
            return 0

        total = len(chunks)
        for start in range(0, total, _MAX_UPSERT_BATCH):
            end = min(start + _MAX_UPSERT_BATCH, total)
            batch_chunks = chunks[start:end]
            batch_vecs = embeddings[start:end]
            self._collection.upsert(
                ids=[c.chunk_id for c in batch_chunks],
                documents=[c.text for c in batch_chunks],
                metadatas=[c.metadata for c in batch_chunks],
                embeddings=[list(e) for e in batch_vecs],
            )
        return total

    def count(self) -> int:
        return self._collection.count()

    def reset(self) -> None:
        """Delete & recreate the collection. Useful between dev runs."""
        self._client.delete_collection(self._collection_name)
        self._collection = self._client.get_or_create_collection(
            name=self._collection_name,
            metadata={"hnsw:space": "cosine"},
        )

    # ---- reads ----

    def query(
        self,
        query_embedding: Sequence[float],
        top_k: int = 5,
        where: dict | None = None,
    ) -> list[dict]:
        """Return top-k chunks. ``where`` supports Chroma metadata filters
        like ``{"service": "paymentservice"}``.

        Raises a descriptive error on dim mismatch -- this happens when you
        switch PROVIDER_MODE (stub 256 / local 384 / bedrock 1024) without
        re-indexing. The fix is always: `codebase-rag index --reset`.
        """
        try:
            res = self._collection.query(
                query_embeddings=[list(query_embedding)],
                n_results=top_k,
                where=where or None,
            )
        except Exception as e:
            msg = str(e)
            if "dimension" in msg.lower():
                raise RuntimeError(
                    f"Embedding dimension mismatch against the existing "
                    f"ChromaDB collection ({self._collection_name!r}). "
                    f"This usually means PROVIDER_MODE changed since the "
                    f"last index. Fix: `uv run codebase-rag index --reset` "
                    f"(or click 'Re-index repo' in the UI). Chroma said: {msg}"
                ) from e
            raise
        out: list[dict] = []
        ids = res.get("ids", [[]])[0]
        docs = res.get("documents", [[]])[0]
        metas = res.get("metadatas", [[]])[0]
        dists = res.get("distances", [[]])[0]
        for i, cid in enumerate(ids):
            out.append({
                "chunk_id": cid,
                "text": docs[i] if i < len(docs) else "",
                "metadata": metas[i] if i < len(metas) else {},
                "distance": dists[i] if i < len(dists) else None,
            })
        return out
