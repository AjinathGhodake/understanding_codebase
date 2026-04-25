"""GET /api/ast/files and /api/ast/tree — drive the AST tree visualization.

These endpoints don't modify the indexer or the graph — they operate
against the same ``get_parsed_files()`` cache so whatever you've indexed
is available for live AST exploration.
"""
from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, HTTPException, Query

from ..ast_parser import ParsedFile, serialize_ast
from ..ast_parser.tree_sitter_parser import LANG_BY_EXT
from ..services.indexer import get_parsed_files
from .schemas import (
    AstFileRow, AstFilesResponse, AstSourceResponse,
    AstTreeNode, AstTreeResponse,
)

router = APIRouter(tags=["ast"])


def _language_for(path: str) -> str:
    ext = Path(path).suffix.lower()
    if ext == ".py":
        return "python"
    return LANG_BY_EXT.get(ext, "other")


@router.get("/ast/files", response_model=AstFilesResponse)
def ast_files(
    service: str | None = Query(None, description="Restrict to one service"),
    language: str | None = Query(None, description="Restrict to one language"),
) -> AstFilesResponse:
    """List all parsed files — populates the file picker in the UI."""
    parsed = get_parsed_files()
    rows: list[AstFileRow] = []
    for pf in parsed:
        lang = _language_for(pf.relative_path)
        if service and pf.service != service:
            continue
        if language and lang != language:
            continue
        rows.append(AstFileRow(
            relative_path=pf.relative_path,
            service=pf.service,
            language=lang,
            symbol_count=len(pf.symbols),
        ))
    # Sort: service → path. Bigger (more symbols) first within a service.
    rows.sort(key=lambda r: (r.service, -r.symbol_count, r.relative_path))
    return AstFilesResponse(files=rows)


def _find_file(parsed: list[ParsedFile], relative_path: str) -> ParsedFile | None:
    for pf in parsed:
        if pf.relative_path == relative_path:
            return pf
    return None


@router.get("/ast/tree", response_model=AstTreeResponse)
def ast_tree(
    file: str = Query(..., description="relative_path of the file to parse"),
    max_nodes: int = Query(400, ge=10, le=5000),
) -> AstTreeResponse:
    """Return the pruned AST tree for one file."""
    parsed = get_parsed_files()
    pf = _find_file(parsed, file)
    if pf is None:
        raise HTTPException(
            status_code=404,
            detail=f"File not found in indexer cache: {file!r}. Re-index the repo first.",
        )
    try:
        tree_dict = serialize_ast(pf.relative_path, pf.source, max_nodes=max_nodes)
    except SyntaxError as e:
        # Return an empty tree + error message so the UI can show it
        # gracefully rather than 500ing.
        return AstTreeResponse(
            file=pf.relative_path,
            service=pf.service,
            language=_language_for(pf.relative_path),
            root=AstTreeNode(id="n0", kind="module", name="(parse error)", line=1, children=[]),
            truncated=False,
            max_nodes=max_nodes,
            parse_error=f"{type(e).__name__}: {e}",
        )
    truncated = bool(tree_dict.pop("truncated", False))
    return AstTreeResponse(
        file=pf.relative_path,
        service=pf.service,
        language=_language_for(pf.relative_path),
        root=AstTreeNode(**tree_dict),
        truncated=truncated,
        max_nodes=max_nodes,
    )


# Max lines we'll ever return in a single drill-down response. A runaway class
# in a generated file could hit tens of thousands of lines; we clamp to keep
# the UI responsive and the payload small.
_MAX_SOURCE_LINES = 2000


@router.get("/ast/source", response_model=AstSourceResponse)
def ast_source(
    file: str = Query(..., description="relative_path of the file"),
    start_line: int = Query(..., ge=1, description="1-based inclusive start line"),
    end_line: int = Query(..., ge=1, description="1-based inclusive end line"),
) -> AstSourceResponse:
    """Return a source slice for one AST node — powers the tree drill-down.

    The frontend knows ``(start_line, end_line)`` from the tree response and
    calls this when the user clicks a function / class / module node so they
    can read the actual body. We serve straight out of the cached
    ``ParsedFile.source`` so there's no disk read per request.
    """
    parsed = get_parsed_files()
    pf = _find_file(parsed, file)
    if pf is None:
        raise HTTPException(
            status_code=404,
            detail=f"File not found in indexer cache: {file!r}. Re-index the repo first.",
        )

    # ``splitlines`` drops the final newline if present, which matches how
    # Python's ast counts lines. Use keepends=False and re-add \n when joining
    # so the UI renders identically to the source file.
    lines = pf.source.splitlines()
    total = len(lines)
    if total == 0:
        return AstSourceResponse(
            file=pf.relative_path,
            service=pf.service,
            language=_language_for(pf.relative_path),
            start_line=1,
            end_line=1,
            source="",
            total_lines=0,
        )

    # Clamp + normalize. Both start/end are 1-based inclusive.
    s = max(1, min(start_line, total))
    e = max(s, min(end_line, total))
    # Cap the slice to protect against gigantic class bodies.
    if e - s + 1 > _MAX_SOURCE_LINES:
        e = s + _MAX_SOURCE_LINES - 1

    # Python list slicing is 0-based half-open; translate.
    snippet = "\n".join(lines[s - 1 : e])
    return AstSourceResponse(
        file=pf.relative_path,
        service=pf.service,
        language=_language_for(pf.relative_path),
        start_line=s,
        end_line=e,
        source=snippet,
        total_lines=total,
    )
