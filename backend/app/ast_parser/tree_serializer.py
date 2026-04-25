"""AST tree serializer for the UI's tree visualization.

Given a source file, produce a *pruned* nested JSON tree suitable for
rendering with React Flow / dagre. Raw ASTs have thousands of low-level
nodes (every keyword, every operator) that would be illegible. We keep
only structurally meaningful ones:

  - Modules, classes, functions (named)
  - Imports
  - Control flow: if, for, while, try, with, return
  - Notable calls at the top level of a function body
  - Module-level assignments (constants / config)

Python uses stdlib ``ast``. Tree-sitter languages use the grammar's own
tree but filtered through the same allowlist so the UI stays uniform.
"""
from __future__ import annotations

import ast
from pathlib import Path
from typing import Any


# ---- Python -----------------------------------------------------------------

# Ordered by how interesting they are for the structural skeleton.
_PY_KEEP: dict[type, str] = {
    ast.Module: "module",
    ast.ClassDef: "class",
    ast.FunctionDef: "function",
    ast.AsyncFunctionDef: "function",
    ast.Import: "import",
    ast.ImportFrom: "import",
    ast.Assign: "assign",
    ast.AnnAssign: "assign",
    ast.If: "if",
    ast.For: "for",
    ast.AsyncFor: "for",
    ast.While: "while",
    ast.Try: "try",
    ast.With: "with",
    ast.AsyncWith: "with",
    ast.Return: "return",
    ast.Raise: "raise",
    ast.Call: "call",
}


def _py_node_name(node: ast.AST) -> str:
    """Short human label for this node."""
    if isinstance(node, ast.Module):
        return "Module"
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
        args = [a.arg for a in node.args.args]
        return f"{node.name}({', '.join(args)})"
    if isinstance(node, ast.ClassDef):
        bases = [_py_expr_to_str(b) for b in node.bases]
        return f"{node.name}" + (f"({', '.join(bases)})" if bases else "")
    if isinstance(node, ast.Import):
        return "import " + ", ".join(a.name for a in node.names)
    if isinstance(node, ast.ImportFrom):
        mod = node.module or "."
        return f"from {mod} import " + ", ".join(a.name for a in node.names)
    if isinstance(node, ast.Assign):
        targets = ", ".join(_py_expr_to_str(t) for t in node.targets)
        return f"{targets} = …"
    if isinstance(node, ast.AnnAssign):
        return f"{_py_expr_to_str(node.target)}: …"
    if isinstance(node, ast.If):
        return f"if {_py_expr_to_str(node.test)}"
    if isinstance(node, (ast.For, ast.AsyncFor)):
        return f"for {_py_expr_to_str(node.target)} in {_py_expr_to_str(node.iter)}"
    if isinstance(node, ast.While):
        return f"while {_py_expr_to_str(node.test)}"
    if isinstance(node, ast.Try):
        return "try"
    if isinstance(node, (ast.With, ast.AsyncWith)):
        items = ", ".join(_py_expr_to_str(i.context_expr) for i in node.items)
        return f"with {items}"
    if isinstance(node, ast.Return):
        if node.value is None:
            return "return"
        return f"return {_py_expr_to_str(node.value)}"
    if isinstance(node, ast.Raise):
        return f"raise {_py_expr_to_str(node.exc)}" if node.exc else "raise"
    if isinstance(node, ast.Call):
        return f"{_py_expr_to_str(node.func)}(…)"
    return type(node).__name__


def _py_expr_to_str(node: ast.AST | None, depth: int = 0) -> str:
    """Render small expressions as compact strings. Truncates aggressively."""
    if node is None or depth > 3:
        return "…"
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return f"{_py_expr_to_str(node.value, depth + 1)}.{node.attr}"
    if isinstance(node, ast.Constant):
        v = repr(node.value)
        return v if len(v) <= 20 else v[:17] + "…"
    if isinstance(node, ast.Call):
        return f"{_py_expr_to_str(node.func, depth + 1)}(…)"
    if isinstance(node, ast.Subscript):
        return f"{_py_expr_to_str(node.value, depth + 1)}[…]"
    if isinstance(node, ast.Tuple):
        return "(" + ", ".join(_py_expr_to_str(e, depth + 1) for e in node.elts[:3]) + ")"
    if isinstance(node, (ast.Compare, ast.BoolOp, ast.BinOp, ast.UnaryOp)):
        return "…"
    return type(node).__name__.lower()


def _py_walk(
    node: ast.AST,
    counter: list[int],
    max_nodes: int,
    parent_kind: str | None = None,
) -> list[dict[str, Any]]:
    """Recursive pruning walk. Returns a list of kept subtrees (may be empty).

    Returning a *list* (rather than Optional[dict]) is what lets a transparent
    container promote **all** of its kept descendants to the parent level.
    The old Optional[dict] behavior silently dropped everything past the
    first when a transparent node had multiple kept children — e.g. a class
    body with two methods would lose both.
    """
    if counter[0] >= max_nodes:
        return []

    node_type = type(node)
    kind = _PY_KEEP.get(node_type)

    # Keep ``Call`` only as direct statement children of a function, not deep
    # inside expressions (otherwise every arg-call clutters the tree).
    if kind == "call" and parent_kind != "function":
        return []

    if kind is None:
        # Transparent node — walk through and promote every kept descendant up
        # to the caller. ``parent_kind`` passes through unchanged so that
        # e.g. an ExpressionStatement wrapping a Call inside a function still
        # sees parent_kind="function" and keeps the call.
        out_children: list[dict[str, Any]] = []
        for child in ast.iter_child_nodes(node):
            out_children.extend(_py_walk(child, counter, max_nodes, parent_kind))
        return out_children

    counter[0] += 1
    idx = counter[0]
    # ``end_lineno`` exists on all stmt/expr nodes since Python 3.8. Module
    # itself doesn't carry one, so we derive it from the deepest descendant
    # below, so the "show full file" drill-down still works.
    out: dict[str, Any] = {
        "id": f"n{idx}",
        "kind": kind,
        "name": _py_node_name(node),
        "line": getattr(node, "lineno", None),
        "end_line": getattr(node, "end_lineno", None),
        "children": [],
    }
    for child in ast.iter_child_nodes(node):
        out["children"].extend(_py_walk(child, counter, max_nodes, parent_kind=kind))
    if out["end_line"] is None:
        # Fall back to the max end_lineno across all descendants.
        best = 0
        for n in ast.walk(node):
            el = getattr(n, "end_lineno", None) or getattr(n, "lineno", 0) or 0
            if el > best:
                best = el
        out["end_line"] = best or None
    return [out]


def serialize_python_ast(source: str, max_nodes: int = 400) -> dict[str, Any]:
    """Parse Python source and return a pruned nested tree."""
    tree = ast.parse(source)
    counter = [0]
    roots = _py_walk(tree, counter, max_nodes)
    total = max(1, source.count("\n") + 1)
    if not roots:
        # Empty file or nothing interesting — still return a root.
        return {"id": "n0", "kind": "module", "name": "Module", "line": 1, "end_line": total, "children": []}
    # In practice ``ast.parse`` always returns a single Module node, so roots
    # has exactly one entry. Be defensive and wrap if somehow it doesn't.
    if len(roots) == 1:
        root = roots[0]
    else:
        root = {
            "id": "n0",
            "kind": "module",
            "name": "Module",
            "line": 1,
            "end_line": total,
            "children": roots,
        }
    root["truncated"] = counter[0] >= max_nodes
    return root


# ---- Tree-sitter languages --------------------------------------------------
#
# For Go/Java/JS/TS/C# we reuse the existing tree-sitter parser's output.
# The raw tree is very verbose (punctuation, keywords, etc.) so we filter to
# a per-language keep-list of node types roughly analogous to the Python set.

_TS_KEEP: dict[str, dict[str, str]] = {
    "go": {
        "source_file":              "module",
        "package_clause":           "import",
        "import_declaration":       "import",
        "import_spec":              "import",
        "function_declaration":     "function",
        "method_declaration":       "function",
        "type_spec":                "class",
        "type_declaration":         "class",
        "if_statement":             "if",
        "for_statement":            "for",
        "return_statement":         "return",
        "call_expression":          "call",
    },
    "java": {
        "program":                  "module",
        "package_declaration":      "import",
        "import_declaration":       "import",
        "class_declaration":        "class",
        "interface_declaration":    "class",
        "enum_declaration":         "class",
        "method_declaration":       "function",
        "constructor_declaration":  "function",
        "if_statement":             "if",
        "for_statement":            "for",
        "while_statement":          "while",
        "try_statement":            "try",
        "return_statement":         "return",
    },
    "javascript": {
        "program":                          "module",
        "import_statement":                 "import",
        # export_statement is intentionally *not* kept — it's a transparent
        # wrapper around the real declaration (class/function/const) and we
        # want the class or function to surface directly in the tree.
        "class_declaration":                "class",
        "function_declaration":             "function",
        "generator_function_declaration":   "function",
        "method_definition":                "function",
        "arrow_function":                   "function",
        "function_expression":              "function",
        "lexical_declaration":              "assign",   # const / let
        "variable_declaration":             "assign",   # var
        "if_statement":                     "if",
        "for_statement":                    "for",
        "for_in_statement":                 "for",
        "for_of_statement":                 "for",
        "while_statement":                  "while",
        "do_statement":                     "while",
        "try_statement":                    "try",
        "switch_statement":                 "if",
        "return_statement":                 "return",
        "throw_statement":                  "raise",
    },
    "typescript": {
        "program":                          "module",
        "import_statement":                 "import",
        "class_declaration":                "class",
        "interface_declaration":            "class",
        "type_alias_declaration":           "class",
        "enum_declaration":                 "class",
        "function_declaration":             "function",
        "function_signature":               "function",
        "method_definition":                "function",
        "method_signature":                 "function",
        "abstract_method_signature":        "function",
        "arrow_function":                   "function",
        "function_expression":              "function",
        "lexical_declaration":              "assign",
        "variable_declaration":             "assign",
        "if_statement":                     "if",
        "for_statement":                    "for",
        "for_in_statement":                 "for",
        "for_of_statement":                 "for",
        "while_statement":                  "while",
        "do_statement":                     "while",
        "try_statement":                    "try",
        "switch_statement":                 "if",
        "return_statement":                 "return",
        "throw_statement":                  "raise",
    },
    "c_sharp": {
        "compilation_unit":         "module",
        "using_directive":          "import",
        "namespace_declaration":    "class",
        "class_declaration":        "class",
        "interface_declaration":    "class",
        "method_declaration":       "function",
        "constructor_declaration":  "function",
        "if_statement":             "if",
        "for_statement":            "for",
        "while_statement":          "while",
        "try_statement":            "try",
        "return_statement":         "return",
    },
}
# TSX is a superset of TypeScript — same keep-list.
# (LANG_BY_EXT maps .tsx → "tsx", which tree_sitter_languages.get_parser
#  handles as its own grammar, but the structural node types we care about
#  are the same as typescript's.)
_TS_KEEP["tsx"] = _TS_KEEP["typescript"]


def _ts_node_name(node: Any, source_bytes: bytes) -> str:
    """Extract a short label from a tree-sitter node."""
    # Try to find a `name` child (common for decl nodes)
    name_node = node.child_by_field_name("name") if hasattr(node, "child_by_field_name") else None
    if name_node is not None:
        return source_bytes[name_node.start_byte:name_node.end_byte].decode("utf-8", errors="replace")
    # Fallback: first line of the node's text, truncated
    text = source_bytes[node.start_byte:node.end_byte].decode("utf-8", errors="replace")
    first = text.splitlines()[0] if text else node.type
    return first[:60] + ("…" if len(first) > 60 else "")


def _ts_walk(
    node: Any,
    source_bytes: bytes,
    keep: dict[str, str],
    counter: list[int],
    max_nodes: int,
) -> list[dict[str, Any]]:
    """Walk a tree-sitter subtree. Returns a list of kept subtrees.

    Returning a list (instead of Optional[dict]) is what makes transparent
    containers like ``class_body``, ``statement_block``, ``export_statement``
    correctly surface *all* their kept children — previously, if a container
    had >1 kept children (e.g. a JS class with multiple methods), the
    ``len(out_children) == 1`` branch would not match and everything got
    dropped, leaving the UI blank or near-blank for most real JS/TS files.
    """
    if counter[0] >= max_nodes:
        return []
    kind = keep.get(node.type)

    if kind is None:
        # Transparent — promote every kept descendant up to the caller.
        out_children: list[dict[str, Any]] = []
        for child in node.children:
            out_children.extend(_ts_walk(child, source_bytes, keep, counter, max_nodes))
        return out_children

    counter[0] += 1
    idx = counter[0]
    start_line = node.start_point[0] + 1 if hasattr(node, "start_point") else None
    # end_point is inclusive of the last row the node spans. It's a 0-based
    # (row, col) tuple from tree-sitter, so +1 to match our 1-based convention.
    end_line = node.end_point[0] + 1 if hasattr(node, "end_point") else None
    out: dict[str, Any] = {
        "id": f"n{idx}",
        "kind": kind,
        "name": _ts_node_name(node, source_bytes),
        "line": start_line,
        "end_line": end_line,
        "children": [],
    }
    for child in node.children:
        out["children"].extend(_ts_walk(child, source_bytes, keep, counter, max_nodes))
    return [out]


def serialize_tree_sitter_ast(source: str, lang_key: str, max_nodes: int = 400) -> dict[str, Any]:
    """Tree-sitter-powered serialization for non-Python languages."""
    from tree_sitter_languages import get_parser  # local import; heavy dep

    total = max(1, source.count("\n") + 1)
    keep = _TS_KEEP.get(lang_key)
    if keep is None:
        return {"id": "n0", "kind": "module", "name": f"({lang_key} unsupported)", "line": 1, "end_line": total, "children": []}

    parser = get_parser(lang_key)
    source_bytes = source.encode("utf-8")
    tree = parser.parse(source_bytes)
    counter = [0]
    roots = _ts_walk(tree.root_node, source_bytes, keep, counter, max_nodes)
    if not roots:
        # Parser returned no kept nodes (empty file, or grammar's root type
        # isn't in our keep-list). Surface an empty module so the UI has
        # something to render instead of silently breaking.
        return {"id": "n0", "kind": "module", "name": "(empty)", "line": 1, "end_line": total, "children": []}
    if len(roots) == 1:
        root = roots[0]
    else:
        # Multiple top-level kept nodes with no single enclosing module.
        # Synthesize a wrapper so the tree always has a single root.
        root = {
            "id": "n0",
            "kind": "module",
            "name": "(module)",
            "line": 1,
            "end_line": total,
            "children": roots,
        }
    root["truncated"] = counter[0] >= max_nodes
    return root


# ---- Dispatch ---------------------------------------------------------------

def serialize_ast(path: str | Path, source: str, max_nodes: int = 400) -> dict[str, Any]:
    """Dispatch on file extension. Returns the pruned tree."""
    ext = Path(path).suffix.lower()
    if ext == ".py":
        return serialize_python_ast(source, max_nodes=max_nodes)
    from .tree_sitter_parser import LANG_BY_EXT
    lang = LANG_BY_EXT.get(ext)
    if lang is None:
        return {
            "id": "n0",
            "kind": "module",
            "name": f"(unsupported extension: {ext})",
            "line": 1,
            "end_line": max(1, source.count("\n") + 1),
            "children": [],
        }
    return serialize_tree_sitter_ast(source, lang, max_nodes=max_nodes)
