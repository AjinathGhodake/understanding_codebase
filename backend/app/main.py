"""FastAPI entrypoint.

Run locally:

    cd backend
    uv run uvicorn app.main:app --reload --port 8000

Frontend hits this on http://localhost:8000. CORS is permissive in dev;
tighten for production.
"""
from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from .api.routes_index import router as index_router
from .api.routes_query import router as query_router
from .api.routes_graph import router as graph_router
from .api.routes_ast import router as ast_router
from .api.schemas import HealthResponse
from .config import settings
from .embeddings import get_embedder
from .llm import get_llm

log = logging.getLogger("codebase-rag")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Warm the singletons at startup so the first /api/query call is fast.
    # In local mode this pre-loads the SentenceTransformer onto MPS (~1s once)
    # instead of blocking the first user-facing request.
    log.info("Warming providers (mode=%s)", settings.provider_mode)
    try:
        emb = get_embedder()
        log.info("Embedder ready: %s (dim=%d)", emb.model_id, emb.dim)
    except Exception as e:
        log.warning("Embedder warm-up failed: %s", e)
    try:
        llm = get_llm()
        log.info("LLM ready: %s", llm.model_id)
    except Exception as e:
        log.warning("LLM warm-up failed: %s", e)
    yield


app = FastAPI(
    title="Codebase RAG Backend",
    version="0.1.0",
    description=(
        "AST parsing + ChromaDB + AWS Bedrock RAG backend for the AgentCamp "
        "Pune 2026 session on AI-Powered Codebase Understanding."
    ),
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health", response_model=HealthResponse, tags=["meta"])
def health() -> HealthResponse:
    if settings.use_stub:
        embed_id, llm_id = "stub-hash-v1", "stub-llm-v1"
    elif settings.use_local:
        embed_id, llm_id = settings.local_embed_model, settings.local_llm_model
    else:  # bedrock
        embed_id, llm_id = settings.embed_model, settings.llm_model
    return HealthResponse(
        provider_mode=settings.provider_mode,
        embedding_model=embed_id,
        llm_model=llm_id,
    )


app.include_router(index_router, prefix="/api")
app.include_router(query_router, prefix="/api")
app.include_router(graph_router, prefix="/api")
app.include_router(ast_router, prefix="/api")
