"""AST-aware chunking.

Rule of thumb from production RAG systems: chunk along **semantic boundaries**
(a function, a class, a module-level docstring block) rather than fixed
character counts. Embeddings produced from these are far more precise at
retrieval time.

Each ``Chunk`` carries rich metadata so the vector store can do hybrid
filter + semantic queries (e.g. "only search paymentservice").
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Iterable

from ..ast_parser import ParsedFile, Symbol


# Tunables. These are conservative for Titan v2 (8192 token input cap).
MAX_CHUNK_CHARS = 6000
MIN_CHUNK_CHARS = 40


@dataclass
class Chunk:
    """A semantically coherent chunk of code ready for embedding."""

    chunk_id: str  # stable id: service:relpath:qualname OR :module
    text: str  # the text that will be embedded
    metadata: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def _module_chunk(pf: ParsedFile) -> Chunk | None:
    """Create a module-level chunk: imports + top-level docstring.

    Keeps the cross-service import signal even when no functions exist.
    """
    import_block = "\n".join(f"import {m}" for m in pf.imports)
    if not import_block.strip():
        return None
    header = f"# {pf.relative_path} (service: {pf.service})\n"
    text = header + import_block
    return Chunk(
        chunk_id=f"{pf.service}:{pf.relative_path}:_module",
        text=text,
        metadata={
            "kind": "module",
            "service": pf.service,
            "relative_path": pf.relative_path,
            "symbol_name": "_module",
            "qualname": "_module",
            "start_line": 1,
            "end_line": max(1, len(import_block.splitlines())),
            "imports_count": len(pf.imports),
        },
    )


def _symbol_chunk(pf: ParsedFile, sym: Symbol) -> Chunk | None:
    if len(sym.source) < MIN_CHUNK_CHARS:
        return None
    text = sym.source
    # Truncate mid-file: better to embed a summary head than skip
    if len(text) > MAX_CHUNK_CHARS:
        text = text[:MAX_CHUNK_CHARS] + "\n# ... (truncated)\n"
    header = (
        f"# {pf.relative_path} :: {sym.qualname}  ({sym.kind})\n"
        f"# service: {pf.service}\n"
    )
    return Chunk(
        # Include start_line in the ID to disambiguate overloads (Java
        # constructors, Go test-table functions, TS overloaded signatures).
        chunk_id=f"{pf.service}:{pf.relative_path}:{sym.qualname}@L{sym.start_line}",
        text=header + text,
        metadata={
            "kind": sym.kind,
            "service": pf.service,
            "relative_path": pf.relative_path,
            "symbol_name": sym.name,
            "qualname": sym.qualname,
            "start_line": sym.start_line,
            "end_line": sym.end_line,
            "has_docstring": sym.docstring is not None,
            "decorators": ",".join(sym.decorators) if sym.decorators else "",
        },
    )


def chunk_parsed_file(pf: ParsedFile) -> list[Chunk]:
    """Produce chunks for one parsed file."""
    if pf.parse_error:
        return []
    chunks: list[Chunk] = []
    mod = _module_chunk(pf)
    if mod is not None:
        chunks.append(mod)
    for sym in pf.symbols:
        # Skip methods whose parent class chunk already covers them *unless*
        # the class is too large; keeping both adds redundancy but improves
        # retrieval at the method level. Trade-off documented for Segment 7.
        c = _symbol_chunk(pf, sym)
        if c is not None:
            chunks.append(c)
    return chunks


def chunk_repo(parsed_files: Iterable[ParsedFile]) -> list[Chunk]:
    out: list[Chunk] = []
    seen: set[str] = set()
    for pf in parsed_files:
        for c in chunk_parsed_file(pf):
            # Belt-and-braces dedup: even with start_line in the id, a
            # pathological file (e.g. generated .pb.go) could emit two
            # nodes at the same line. Keep the first.
            if c.chunk_id in seen:
                continue
            seen.add(c.chunk_id)
            out.append(c)
    return out
