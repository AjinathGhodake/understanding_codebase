"""Pydantic request/response models for the API.

Keeping these in one place makes it easy to generate a frontend types file
(e.g. via ``openapi-typescript``).
"""
from __future__ import annotations

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    status: str = "ok"
    provider_mode: str
    embedding_model: str
    llm_model: str


class IndexRequest(BaseModel):
    repo_path: str | None = Field(
        None, description="Path to the repo to index. Defaults to TARGET_REPO_PATH env."
    )
    reset: bool = Field(
        False, description="If true, clear existing collection before indexing."
    )


class IndexResponse(BaseModel):
    repo_path: str
    files_parsed: int
    files_with_errors: int
    services: list[str]
    chunks_indexed: int
    embedding_model: str
    provider_mode: str
    elapsed_seconds: float
    errors: list[str] = []


class QueryRequest(BaseModel):
    question: str = Field(..., min_length=3)
    top_k: int = Field(6, ge=1, le=20)
    service_filter: str | None = Field(
        None, description="Restrict retrieval to a single service (e.g. 'paymentservice')."
    )
    max_tokens: int = Field(1024, ge=64, le=4096)


class SourceChunk(BaseModel):
    chunk_id: str
    service: str | None = None
    relative_path: str | None = None
    qualname: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    distance: float | None = None
    text: str


class QueryResponse(BaseModel):
    question: str
    answer: str
    sources: list[SourceChunk]


class ServiceRow(BaseModel):
    service: str
    files: int
    symbols: int
    depends_on: list[str]
    depended_on_by: list[str]
    fan_out: int
    fan_in: int


class GraphEdge(BaseModel):
    source: str
    target: str
    weight: int
    is_cycle: bool = Field(
        False,
        description="True if this edge participates in a circular dependency. Rendered red in the UI.",
    )


class GraphResponse(BaseModel):
    nodes: list[ServiceRow]
    edges: list[GraphEdge]


class AstFileRow(BaseModel):
    """One entry in the /api/ast/files picker."""
    relative_path: str
    service: str
    language: str  # "python" | "go" | "java" | "javascript" | "typescript" | "c_sharp" | "other"
    symbol_count: int


class AstFilesResponse(BaseModel):
    files: list[AstFileRow]


class AstTreeNode(BaseModel):
    """Recursive pruned AST node returned to the UI."""
    id: str
    kind: str   # module | class | function | import | if | for | while | try | with | return | raise | call | assign
    name: str
    line: int | None = None
    end_line: int | None = None  # 1-based inclusive; drives the source drill-down
    children: list["AstTreeNode"] = []


class AstTreeResponse(BaseModel):
    file: str
    service: str
    language: str
    root: AstTreeNode
    truncated: bool = False
    max_nodes: int
    parse_error: str | None = None


AstTreeNode.model_rebuild()


class AstSourceResponse(BaseModel):
    """Source slice for one AST node (drill-down from the tree view)."""
    file: str
    service: str
    language: str
    start_line: int
    end_line: int
    source: str
    total_lines: int  # total lines in the file — useful for the "of N" label
