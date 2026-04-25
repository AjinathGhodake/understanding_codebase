"""End-to-end RAG query engine.

This is the "wow moment" pipeline from Segment 6:

    User question
        -> embed question
        -> retrieve top-k chunks from ChromaDB (optionally filtered)
        -> build prompt
        -> Claude (Bedrock) answers, grounded in the chunks
        -> return answer + sources

Sources are returned alongside the answer so the demo can show traceability.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..embeddings import get_embedder, Embedder
from ..llm import get_llm, LLM
from ..vectorstore import ChromaStore


SYSTEM_PREFIX = (
    "You are a codebase analyst. Use ONLY the code context below to answer. "
    "If the answer is not in the context, say so explicitly. "
    "When you reference behavior, cite the file path and function name in "
    "parentheses like (service/path/file.py::QualName). Be concise."
)


@dataclass
class Answer:
    question: str
    answer: str
    sources: list[dict] = field(default_factory=list)

    def render(self) -> str:
        lines = [f"Q: {self.question}", "", self.answer, "", "Sources:"]
        for s in self.sources:
            md = s.get("metadata", {})
            lines.append(
                f"  - {md.get('service', '?')}/{md.get('relative_path', '?')}"
                f"  :: {md.get('qualname', '?')}  (lines "
                f"{md.get('start_line', '?')}-{md.get('end_line', '?')})"
            )
        return "\n".join(lines)


class QueryEngine:
    def __init__(
        self,
        store: ChromaStore,
        embedder: Optional[Embedder] = None,
        llm: Optional[LLM] = None,
    ) -> None:
        self.store = store
        self.embedder = embedder or get_embedder()
        self.llm = llm or get_llm()

    def _retrieve_and_build_prompt(
        self,
        question: str,
        *,
        top_k: int,
        service_filter: str | None,
    ) -> tuple[str, list[dict]]:
        """Common retrieval + prompt assembly used by ``ask`` and ``ask_stream``."""
        q_vec = self.embedder.embed_one(question)
        where = {"service": service_filter} if service_filter else None
        hits = self.store.query(q_vec, top_k=top_k, where=where)

        context_blocks: list[str] = []
        for h in hits:
            md = h.get("metadata", {})
            header = (
                f"[{md.get('service','?')}/{md.get('relative_path','?')} "
                f":: {md.get('qualname','?')}]"
            )
            context_blocks.append(f"{header}\n{h['text']}")
        context = "\n\n---\n\n".join(context_blocks) if context_blocks else "(no matches)"

        prompt = (
            f"{SYSTEM_PREFIX}\n\n"
            f"=== CODE CONTEXT ===\n{context}\n=== END CONTEXT ===\n\n"
            f"Question: {question}\nAnswer:"
        )
        return prompt, hits

    def ask(
        self,
        question: str,
        *,
        top_k: int = 6,
        service_filter: str | None = None,
        max_tokens: int = 1024,
    ) -> Answer:
        prompt, hits = self._retrieve_and_build_prompt(
            question, top_k=top_k, service_filter=service_filter
        )
        answer_text = self.llm.complete(prompt, max_tokens=max_tokens)
        return Answer(question=question, answer=answer_text, sources=hits)

    def ask_stream(
        self,
        question: str,
        *,
        top_k: int = 6,
        service_filter: str | None = None,
        max_tokens: int = 1024,
    ):
        """Yield event dicts as the answer is produced.

        Emits in order:
          {"type": "sources", "data": [hits...]}   -- once, before the LLM runs
          {"type": "token",   "data": "<chunk>"}   -- many, as tokens arrive
          {"type": "done"}                         -- once, at the end

        The frontend can render the sources panel immediately (they come from
        Chroma in <20 ms) while tokens stream into the answer panel.
        """
        prompt, hits = self._retrieve_and_build_prompt(
            question, top_k=top_k, service_filter=service_filter
        )

        # 1. Emit sources first so the UI can populate the panel instantly.
        yield {"type": "sources", "data": hits}

        # 2. Stream tokens. All three LLM adapters implement stream_complete.
        stream_fn = getattr(self.llm, "stream_complete", None)
        if stream_fn is None:
            # Defensive fallback — should not happen for stub/local/bedrock.
            full = self.llm.complete(prompt, max_tokens=max_tokens)
            yield {"type": "token", "data": full}
        else:
            for tok in stream_fn(prompt, max_tokens=max_tokens):
                if tok:
                    yield {"type": "token", "data": tok}

        # 3. Terminal event.
        yield {"type": "done"}


def build_default_engine() -> QueryEngine:
    """Construct a QueryEngine using settings from config (stub or bedrock)."""
    return QueryEngine(store=ChromaStore())
