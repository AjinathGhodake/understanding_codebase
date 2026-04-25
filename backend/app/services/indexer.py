"""End-to-end indexer.

Parse repo -> chunk -> embed -> upsert into ChromaDB. Returns a report
with counts + timings for the UI / CLI to display.

Also maintains a lightweight in-memory cache of the parsed files so the
graph endpoint can reuse them without re-parsing the repo.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Optional

from ..ast_parser import parse_repo, ParsedFile
from ..chunking import chunk_repo
from ..embeddings import get_embedder
from ..vectorstore import ChromaStore
from ..config import settings


@dataclass
class IndexReport:
    repo_path: str
    files_parsed: int
    files_with_errors: int
    services: list[str]
    chunks_indexed: int
    embedding_model: str
    provider_mode: str
    elapsed_seconds: float
    errors: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


# Simple in-process cache keyed by repo path. Good enough for the demo;
# for production you'd persist this alongside the vector store.
_STATE: dict[str, dict] = {}


def get_index_state(repo_path: str | Path | None = None) -> Optional[dict]:
    key = str(Path(repo_path or settings.target_repo_path).resolve())
    return _STATE.get(key)


def _set_index_state(repo_path: str | Path, parsed: list[ParsedFile], report: IndexReport) -> None:
    key = str(Path(repo_path).resolve())
    _STATE[key] = {"parsed": parsed, "report": report}


def index_repo(
    repo_path: str | Path | None = None,
    *,
    reset: bool = False,
    store: Optional[ChromaStore] = None,
) -> IndexReport:
    repo_path = Path(repo_path or settings.target_repo_path).resolve()
    if not repo_path.exists():
        raise FileNotFoundError(
            f"Target repo not found at {repo_path}. "
            f"Run backend/scripts/clone_repo.sh first."
        )

    t0 = time.perf_counter()
    parsed = parse_repo(repo_path)
    chunks = chunk_repo(parsed)

    embedder = get_embedder()
    texts = [c.text for c in chunks]
    vectors = embedder.embed(texts) if texts else []

    store = store or ChromaStore()
    if reset:
        store.reset()
    n = store.upsert_chunks(chunks, vectors)

    elapsed = time.perf_counter() - t0

    errors = [f"{p.relative_path}: {p.parse_error}" for p in parsed if p.parse_error]
    services = sorted({p.service for p in parsed})

    report = IndexReport(
        repo_path=str(repo_path),
        files_parsed=len(parsed) - len(errors),
        files_with_errors=len(errors),
        services=services,
        chunks_indexed=n,
        embedding_model=embedder.model_id,
        provider_mode=settings.provider_mode,
        elapsed_seconds=round(elapsed, 3),
        errors=errors[:20],
    )
    _set_index_state(repo_path, parsed, report)
    return report


def get_parsed_files(repo_path: str | Path | None = None) -> list[ParsedFile]:
    """Return cached parsed files, or re-parse if cache is empty."""
    state = get_index_state(repo_path)
    if state and "parsed" in state:
        return state["parsed"]
    path = Path(repo_path or settings.target_repo_path).resolve()
    parsed = parse_repo(path)
    _STATE[str(path)] = {"parsed": parsed, "report": None}
    return parsed
