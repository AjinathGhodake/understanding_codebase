"""Python AST parser.

Extracts structured symbol & dependency information from Python source:
  - Module-level imports (normalized)
  - Function and class definitions with line ranges, signatures, docstrings
  - Function calls (for building a call graph / dependency graph later)

Design notes
------------
This is intentionally the *foundation* for Day 1-3. Downstream modules
(chunker, embedder, graph builder) consume ``ParsedFile`` objects and
should never re-parse source.

We treat "which service a file belongs to" as purely a path convention:
a file at ``<repo>/src/<service_name>/...`` belongs to ``<service_name>``.
This matches Online Boutique's layout.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field, asdict
from pathlib import Path
from typing import Iterable, Iterator


# ---------- Data classes ----------


@dataclass
class Symbol:
    """A top-level or nested named symbol (function or class)."""

    name: str
    kind: str  # "function" | "class" | "method"
    qualname: str  # e.g. "EmailService.send_order_confirmation"
    start_line: int
    end_line: int
    signature: str  # textual signature line, e.g. "def foo(x, y=1)"
    docstring: str | None
    source: str  # the symbol's source text (for embedding/chunking)
    decorators: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class CallEdge:
    """A function call discovered inside a symbol. Used for call graph."""

    caller_qualname: str  # the function/method containing the call
    callee_name: str  # the called name as written (e.g. "payment.charge")
    line: int

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class ParsedFile:
    path: str  # absolute path
    relative_path: str  # path relative to repo root
    service: str  # derived from path, e.g. "emailservice"
    imports: list[str]  # flat list of imported module names
    symbols: list[Symbol]
    calls: list[CallEdge]
    source: str  # raw source (useful for module-level chunk)
    parse_error: str | None = None

    def to_dict(self) -> dict:
        return {
            "path": self.path,
            "relative_path": self.relative_path,
            "service": self.service,
            "imports": self.imports,
            "symbols": [s.to_dict() for s in self.symbols],
            "calls": [c.to_dict() for c in self.calls],
            "parse_error": self.parse_error,
        }


# ---------- Helpers ----------


def _service_from_path(file_path: Path, repo_root: Path) -> str:
    """Infer service name from repo-relative path.

    Online Boutique layout: ``<repo>/src/<service>/<file>.py`` -> service = <service>.
    Fall back to the top-level directory otherwise.
    """
    try:
        rel = file_path.relative_to(repo_root)
    except ValueError:
        return "_unknown"
    parts = rel.parts
    if len(parts) >= 2 and parts[0] == "src":
        return parts[1]
    return parts[0] if parts else "_unknown"


def _get_signature(
    node: ast.FunctionDef | ast.AsyncFunctionDef, source_lines: list[str]
) -> str:
    """Return the textual signature line (best-effort, first line of the def)."""
    # Signature is the first line of the def up to the colon.
    line = source_lines[node.lineno - 1].strip()
    if ":" in line:
        line = line.split(":", 1)[0] + ":"
    return line


def _decorator_names(node) -> list[str]:
    out: list[str] = []
    for dec in getattr(node, "decorator_list", []):
        try:
            out.append(ast.unparse(dec))
        except Exception:
            pass
    return out


def _extract_symbol_source(node, source_lines: list[str]) -> str:
    start = node.lineno - 1
    end = getattr(node, "end_lineno", node.lineno) or node.lineno
    return "\n".join(source_lines[start:end])


def _collect_imports(tree: ast.AST) -> list[str]:
    imports: list[str] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.append(alias.name)
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            for alias in node.names:
                full = f"{module}.{alias.name}" if module else alias.name
                imports.append(full)
    # de-dup while preserving order
    seen: set[str] = set()
    out: list[str] = []
    for m in imports:
        if m not in seen:
            seen.add(m)
            out.append(m)
    return out


def _collect_calls(func_node, caller_qualname: str) -> list[CallEdge]:
    edges: list[CallEdge] = []
    for node in ast.walk(func_node):
        if isinstance(node, ast.Call):
            try:
                callee = ast.unparse(node.func)
            except Exception:
                callee = "<unparseable>"
            edges.append(CallEdge(caller_qualname, callee, node.lineno))
    return edges


def _walk_symbols(
    tree: ast.Module, source_lines: list[str]
) -> tuple[list[Symbol], list[CallEdge]]:
    symbols: list[Symbol] = []
    calls: list[CallEdge] = []

    def visit(node, qual_prefix: str):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            qual = f"{qual_prefix}{node.name}" if qual_prefix else node.name
            kind = "method" if qual_prefix else "function"
            sym = Symbol(
                name=node.name,
                kind=kind,
                qualname=qual,
                start_line=node.lineno,
                end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
                signature=_get_signature(node, source_lines),
                docstring=ast.get_docstring(node),
                source=_extract_symbol_source(node, source_lines),
                decorators=_decorator_names(node),
            )
            symbols.append(sym)
            calls.extend(_collect_calls(node, qual))
            # functions don't contain other top-level symbols in our model
        elif isinstance(node, ast.ClassDef):
            qual = f"{qual_prefix}{node.name}" if qual_prefix else node.name
            sym = Symbol(
                name=node.name,
                kind="class",
                qualname=qual,
                start_line=node.lineno,
                end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
                signature=f"class {node.name}:",
                docstring=ast.get_docstring(node),
                source=_extract_symbol_source(node, source_lines),
                decorators=_decorator_names(node),
            )
            symbols.append(sym)
            for child in node.body:
                visit(child, f"{qual}.")

    for top in tree.body:
        visit(top, "")
    return symbols, calls


# ---------- Public API ----------


def parse_file(path: str | Path, repo_root: str | Path) -> ParsedFile:
    """Parse a single Python file into a ``ParsedFile``.

    Never raises on syntax errors; returns a ``ParsedFile`` with ``parse_error`` set.
    """
    path = Path(path).resolve()
    repo_root = Path(repo_root).resolve()
    try:
        source = path.read_text(encoding="utf-8", errors="replace")
    except OSError as e:
        return ParsedFile(
            path=str(path),
            relative_path=str(path),
            service=_service_from_path(path, repo_root),
            imports=[],
            symbols=[],
            calls=[],
            source="",
            parse_error=f"read_error: {e}",
        )

    try:
        tree = ast.parse(source, filename=str(path))
    except SyntaxError as e:
        return ParsedFile(
            path=str(path),
            relative_path=(
                str(path.relative_to(repo_root))
                if path.is_relative_to(repo_root)
                else str(path)
            ),
            service=_service_from_path(path, repo_root),
            imports=[],
            symbols=[],
            calls=[],
            source=source,
            parse_error=f"syntax_error: {e}",
        )

    source_lines = source.splitlines()
    imports = _collect_imports(tree)
    symbols, calls = _walk_symbols(tree, source_lines)

    return ParsedFile(
        path=str(path),
        relative_path=(
            str(path.relative_to(repo_root))
            if path.is_relative_to(repo_root)
            else str(path)
        ),
        service=_service_from_path(path, repo_root),
        imports=imports,
        symbols=symbols,
        calls=calls,
        source=source,
    )


def iter_python_files(repo_root: str | Path) -> Iterator[Path]:
    """Yield .py files under repo_root, skipping common junk dirs."""
    repo_root = Path(repo_root)
    skip_dirs = {
        ".git",
        "__pycache__",
        ".venv",
        "venv",
        "node_modules",
        "build",
        "dist",
        ".tox",
    }
    for p in repo_root.rglob("*.py"):
        if any(part in skip_dirs for part in p.parts):
            continue
        yield p


def parse_repo(repo_root: str | Path) -> list[ParsedFile]:
    """Parse every Python file under ``repo_root``."""
    repo_root = Path(repo_root)
    return [parse_file(p, repo_root) for p in iter_python_files(repo_root)]
