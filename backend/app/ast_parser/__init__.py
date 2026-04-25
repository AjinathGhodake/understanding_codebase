"""AST parsing facade.

Dispatches on file extension:
  - ``.py``              -> Python stdlib ``ast`` (fast, exhaustive for Python)
  - ``.go .java .js .ts .tsx .mjs .cjs .cs`` -> tree-sitter
  - everything else      -> skipped

Every backend emits the same ``ParsedFile`` / ``Symbol`` / ``CallEdge``
dataclasses so downstream (chunker, graph, embedder) stays identical.
"""
from __future__ import annotations

from pathlib import Path
from typing import Iterator

from .python_parser import (
    ParsedFile, Symbol, CallEdge,
    parse_file as _parse_python,
)
from . import tree_sitter_parser as _ts
from .tree_serializer import serialize_ast


__all__ = [
    "ParsedFile", "Symbol", "CallEdge",
    "parse_file", "parse_repo",
    "iter_source_files",
    "SUPPORTED_EXTENSIONS",
    "serialize_ast",
]


SUPPORTED_EXTENSIONS: set[str] = {".py", *_ts.LANG_BY_EXT.keys()}


def parse_file(path: str | Path, repo_root: str | Path) -> ParsedFile:
    """Parse any supported file. Unsupported extensions return a
    ``ParsedFile`` with ``parse_error`` set, not an exception.
    """
    ext = Path(path).suffix.lower()
    if ext == ".py":
        return _parse_python(path, repo_root)
    if ext in _ts.LANG_BY_EXT:
        return _ts.parse_file(path, repo_root)
    # Fallback: make it explicit rather than silently skipping
    p = Path(path).resolve()
    root = Path(repo_root).resolve()
    from .python_parser import _service_from_path
    rel = str(p.relative_to(root)) if p.is_relative_to(root) else str(p)
    return ParsedFile(
        path=str(p),
        relative_path=rel,
        service=_service_from_path(p, root),
        imports=[], symbols=[], calls=[], source="",
        parse_error=f"unsupported_extension: {ext}",
    )


_SKIP_DIRS = {
    ".git", "__pycache__", ".venv", "venv", "node_modules",
    "build", "dist", ".tox", ".mypy_cache", ".pytest_cache",
    "target",           # Java/maven build output
    "bin", "obj",       # C# build output
    "genproto", "genfiles",  # protobuf-generated stubs — comment out if you
                             # want those indexed
}


def iter_source_files(repo_root: str | Path) -> Iterator[Path]:
    """Yield every source file with a supported extension under repo_root,
    skipping common vendor / build / cache directories.
    """
    repo_root = Path(repo_root)
    for p in repo_root.rglob("*"):
        if not p.is_file():
            continue
        if any(part in _SKIP_DIRS for part in p.parts):
            continue
        if p.suffix.lower() in SUPPORTED_EXTENSIONS:
            yield p


def parse_repo(repo_root: str | Path) -> list[ParsedFile]:
    """Parse every supported source file under ``repo_root``."""
    repo_root = Path(repo_root)
    return [parse_file(p, repo_root) for p in iter_source_files(repo_root)]
