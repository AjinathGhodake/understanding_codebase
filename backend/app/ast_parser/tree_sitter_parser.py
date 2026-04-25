"""Tree-sitter based parser for non-Python languages.

Produces the same ``ParsedFile`` / ``Symbol`` shape that ``python_parser``
emits, so every downstream module (chunker, embedder, graph builder)
works unchanged.

**Scope for Day 4:** symbols (functions / methods / classes / types) and
imports. Per-language call-graph extraction is intentionally skipped —
the shapes differ too much across Go/Java/JS/C# to get a clean signal
in one pass. Follow-up work.

**Languages enabled:** Go, Java, JavaScript, TypeScript, C#.
Add another language by extending ``LANG_CONFIG``.
"""
from __future__ import annotations

from pathlib import Path
from typing import NamedTuple

from .python_parser import ParsedFile, Symbol, CallEdge, _service_from_path


# ---------- language config ----------

# Map file extensions to the grammar name used by tree_sitter_languages.
LANG_BY_EXT: dict[str, str] = {
    ".go":   "go",
    ".java": "java",
    ".js":   "javascript",
    ".jsx":  "javascript",
    ".mjs":  "javascript",
    ".cjs":  "javascript",
    ".ts":   "typescript",
    ".tsx":  "tsx",
    ".cs":   "c_sharp",
}


class SymbolSpec(NamedTuple):
    """Declarative description of one symbol kind in a language.

    ``node_type``   — the tree-sitter node we treat as a symbol.
    ``kind``        — label stored on ``Symbol.kind``.
    ``name_field``  — field on the node that holds the identifier.
    """
    node_type: str
    kind: str
    name_field: str


# Each language: symbol specs + the node types whose text is an import path.
LANG_CONFIG: dict[str, dict] = {
    "go": {
        "symbols": [
            SymbolSpec("function_declaration", "function", "name"),
            SymbolSpec("method_declaration",   "method",   "name"),
            SymbolSpec("type_spec",            "type",     "name"),
        ],
        "import_node_types": ["import_spec"],
    },
    "java": {
        "symbols": [
            SymbolSpec("class_declaration",     "class",     "name"),
            SymbolSpec("interface_declaration", "interface", "name"),
            SymbolSpec("enum_declaration",      "enum",      "name"),
            SymbolSpec("method_declaration",    "method",    "name"),
            SymbolSpec("constructor_declaration", "method",  "name"),
        ],
        "import_node_types": ["import_declaration"],
    },
    "javascript": {
        "symbols": [
            SymbolSpec("function_declaration", "function", "name"),
            SymbolSpec("class_declaration",    "class",    "name"),
            SymbolSpec("method_definition",    "method",   "name"),
        ],
        "import_node_types": ["import_statement"],
    },
    "typescript": {
        "symbols": [
            SymbolSpec("function_declaration",  "function",  "name"),
            SymbolSpec("class_declaration",     "class",     "name"),
            SymbolSpec("interface_declaration", "interface", "name"),
            SymbolSpec("method_definition",     "method",    "name"),
            SymbolSpec("method_signature",      "method",    "name"),
        ],
        "import_node_types": ["import_statement"],
    },
    "tsx": {
        "symbols": [
            SymbolSpec("function_declaration",  "function",  "name"),
            SymbolSpec("class_declaration",     "class",     "name"),
            SymbolSpec("interface_declaration", "interface", "name"),
            SymbolSpec("method_definition",     "method",    "name"),
        ],
        "import_node_types": ["import_statement"],
    },
    "c_sharp": {
        "symbols": [
            SymbolSpec("class_declaration",     "class",     "name"),
            SymbolSpec("interface_declaration", "interface", "name"),
            SymbolSpec("struct_declaration",    "struct",    "name"),
            SymbolSpec("method_declaration",    "method",    "name"),
            SymbolSpec("constructor_declaration", "method",  "name"),
        ],
        "import_node_types": ["using_directive"],
    },
}


# ---------- tree-sitter wrapper ----------

# Lazy — importing at module import time would force a native load even
# for Python-only codebases.
_parser_cache: dict[str, object] = {}


def _get_parser(lang_name: str):
    if lang_name in _parser_cache:
        return _parser_cache[lang_name]
    from tree_sitter_languages import get_parser  # type: ignore
    p = get_parser(lang_name)
    _parser_cache[lang_name] = p
    return p


# ---------- helpers ----------

def _text(node, source: bytes) -> str:
    return source[node.start_byte:node.end_byte].decode("utf-8", errors="replace")


def _strip_quotes(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] in ("'", '"', "`") and s[-1] == s[0]:
        return s[1:-1]
    return s


def _normalize_import(raw_text: str, lang: str) -> str:
    """Language-aware cleanup of an import-node's text."""
    t = raw_text.strip().rstrip(";").strip()
    if lang == "go":
        # import_spec text looks like '"fmt"' or 'alias "path"'
        parts = t.split()
        return _strip_quotes(parts[-1])
    if lang == "java":
        # 'import foo.bar.Baz' or 'import static foo.bar.Baz.method'
        return t.removeprefix("import").strip().removeprefix("static").strip()
    if lang in ("javascript", "typescript", "tsx"):
        # 'import X from "pkg"', 'import "pkg"', 'import { a } from "pkg"'
        if "from" in t:
            t = t.rsplit("from", 1)[-1].strip()
        else:
            t = t.removeprefix("import").strip()
        return _strip_quotes(t)
    if lang == "c_sharp":
        return t.removeprefix("using").strip().removeprefix("static").strip()
    return t


def _walk_nodes(root):
    """Depth-first iterator over every descendant node."""
    cursor = root.walk()
    reached_end = False
    while not reached_end:
        yield cursor.node
        if cursor.goto_first_child():
            continue
        while not cursor.goto_next_sibling():
            if not cursor.goto_parent():
                reached_end = True
                break


def _qualname_for(node, name: str) -> str:
    """Best-effort qualified name: walk up and prepend enclosing class/struct."""
    parts = [name]
    p = node.parent
    while p is not None:
        if p.type in (
            "class_declaration", "interface_declaration",
            "struct_declaration", "enum_declaration",
            "type_spec",  # Go type wrapping
        ):
            n = p.child_by_field_name("name")
            if n is not None:
                parts.append(_text(n, p.tree.text if hasattr(p.tree, "text") else b""))
        p = p.parent
    return ".".join(reversed(parts))  # simple concat; good enough


# ---------- public API ----------

def can_parse(path: str | Path) -> bool:
    return Path(path).suffix.lower() in LANG_BY_EXT


def parse_file(path: str | Path, repo_root: str | Path) -> ParsedFile:
    path = Path(path).resolve()
    repo_root = Path(repo_root).resolve()
    ext = path.suffix.lower()

    lang = LANG_BY_EXT.get(ext)
    if lang is None:
        return ParsedFile(
            path=str(path),
            relative_path=str(path.relative_to(repo_root)) if path.is_relative_to(repo_root) else str(path),
            service=_service_from_path(path, repo_root),
            imports=[], symbols=[], calls=[], source="",
            parse_error=f"unsupported_extension: {ext}",
        )

    config = LANG_CONFIG[lang]

    try:
        source_bytes = path.read_bytes()
    except OSError as e:
        return ParsedFile(
            path=str(path),
            relative_path=str(path),
            service=_service_from_path(path, repo_root),
            imports=[], symbols=[], calls=[], source="",
            parse_error=f"read_error: {e}",
        )

    parser = _get_parser(lang)
    tree = parser.parse(source_bytes)
    root = tree.root_node
    source_text = source_bytes.decode("utf-8", errors="replace")

    # 1. symbols
    sym_types = {spec.node_type: spec for spec in config["symbols"]}
    symbols: list[Symbol] = []
    # Use _text on the FULL source bytes for slicing
    for node in _walk_nodes(root):
        spec = sym_types.get(node.type)
        if spec is None:
            continue
        name_node = node.child_by_field_name(spec.name_field)
        if name_node is None:
            continue
        name = _text(name_node, source_bytes)
        # qualname: prepend nearest enclosing class/struct/interface name
        qual_parts = [name]
        p = node.parent
        while p is not None:
            if p.type in (
                "class_declaration", "interface_declaration",
                "struct_declaration", "enum_declaration",
            ):
                pn = p.child_by_field_name("name")
                if pn is not None:
                    qual_parts.append(_text(pn, source_bytes))
            p = p.parent
        qualname = ".".join(reversed(qual_parts))

        sig_line_idx = node.start_point[0]
        signature_line = source_text.splitlines()[sig_line_idx].strip() if sig_line_idx < len(source_text.splitlines()) else ""

        symbols.append(Symbol(
            name=name,
            kind=spec.kind,
            qualname=qualname,
            start_line=node.start_point[0] + 1,
            end_line=node.end_point[0] + 1,
            signature=signature_line,
            docstring=None,  # not trivially available across languages
            source=_text(node, source_bytes),
            decorators=[],
        ))

    # 2. imports
    import_types = set(config["import_node_types"])
    imports: list[str] = []
    seen: set[str] = set()
    for node in _walk_nodes(root):
        if node.type in import_types:
            raw = _text(node, source_bytes)
            norm = _normalize_import(raw, lang)
            if norm and norm not in seen:
                seen.add(norm)
                imports.append(norm)

    return ParsedFile(
        path=str(path),
        relative_path=str(path.relative_to(repo_root)) if path.is_relative_to(repo_root) else str(path),
        service=_service_from_path(path, repo_root),
        imports=imports,
        symbols=symbols,
        calls=[],  # cross-language call extraction deferred
        source=source_text,
    )
