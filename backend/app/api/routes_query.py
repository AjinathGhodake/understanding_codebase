"""POST /query (buffered) and POST /query/stream (SSE) endpoints — the RAG hot path."""
from __future__ import annotations

import json

from fastapi import APIRouter
from fastapi.responses import StreamingResponse

from ..rag import build_default_engine
from .schemas import QueryRequest, QueryResponse, SourceChunk

router = APIRouter(tags=["query"])


def _hits_to_sources(hits: list[dict]) -> list[SourceChunk]:
    sources: list[SourceChunk] = []
    for s in hits:
        md = s.get("metadata", {}) or {}
        sources.append(SourceChunk(
            chunk_id=s.get("chunk_id", ""),
            service=md.get("service"),
            relative_path=md.get("relative_path"),
            qualname=md.get("qualname"),
            start_line=md.get("start_line"),
            end_line=md.get("end_line"),
            distance=s.get("distance"),
            text=s.get("text", ""),
        ))
    return sources


@router.post("/query", response_model=QueryResponse)
def query(req: QueryRequest) -> QueryResponse:
    engine = build_default_engine()
    ans = engine.ask(
        req.question,
        top_k=req.top_k,
        service_filter=req.service_filter,
        max_tokens=req.max_tokens,
    )
    return QueryResponse(
        question=ans.question,
        answer=ans.answer,
        sources=_hits_to_sources(ans.sources),
    )


def _sse(event: str, data) -> bytes:
    """Format a single Server-Sent Events message."""
    payload = json.dumps(data, default=str)
    return f"event: {event}\ndata: {payload}\n\n".encode("utf-8")


@router.post("/query/stream")
def query_stream(req: QueryRequest) -> StreamingResponse:
    """Stream the answer as Server-Sent Events.

    Emits three event types:
      - ``sources``: [SourceChunk, ...]   fires once, immediately after retrieval
      - ``token``:   {"text": "..."}      fires many times as the LLM generates
      - ``done``:    {}                   fires once, terminal
    """
    engine = build_default_engine()

    def generator():
        try:
            for ev in engine.ask_stream(
                req.question,
                top_k=req.top_k,
                service_filter=req.service_filter,
                max_tokens=req.max_tokens,
            ):
                kind = ev["type"]
                if kind == "sources":
                    yield _sse("sources", [s.model_dump() for s in _hits_to_sources(ev["data"])])
                elif kind == "token":
                    yield _sse("token", {"text": ev["data"]})
                elif kind == "done":
                    yield _sse("done", {})
        except Exception as e:
            yield _sse("error", {"message": str(e)})

    return StreamingResponse(
        generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            # Tell nginx / proxies not to buffer
            "X-Accel-Buffering": "no",
        },
    )
