"""Service & module dependency graph from AST data.

Two levels of graph:
  - File-level import graph (one node per file)
  - Service-level dependency graph (one node per service, edges aggregated)

The service graph is what Segment 4 of the talk visualizes.
"""
from __future__ import annotations

import re
from collections import defaultdict
from pathlib import Path
from typing import Iterable

import networkx as nx

from ..ast_parser import ParsedFile


# ----- Runtime (gRPC / env-var) edge detection --------------------------------
# Polyglot microservice demos (e.g. Online Boutique) rarely express inter-
# service dependencies as source-level imports — services talk over the
# network via gRPC. To surface those edges, we scan each file's source for
# well-known patterns that reference *another* service by name:
#
#   - Env vars: FOO_SERVICE_ADDR, FOO_SVC_ADDR
#   - gRPC stubs / clients: NewFooServiceClient, FooServiceClient, FooServiceStub
#   - Python generated code: foo_service_stub
#
# Matching is case-insensitive and anchored on the service "stem" (the service
# name with any trailing "service" suffix stripped — "cartservice" -> "cart").
# Only the anchored patterns above are matched, so bare words like "cart" in
# business logic don't produce false positives.


def _service_stem(service: str) -> str:
    s = service.lower()
    if s.endswith("service") and len(s) > len("service"):
        return s[: -len("service")]
    return s


def _build_runtime_regex(service: str) -> re.Pattern | None:
    """Regex that matches network-level references to ``service`` in source.

    Returns None if the stem is too short to match safely (< 3 chars).
    """
    stem = _service_stem(service)
    if len(stem) < 3:
        return None
    s = re.escape(stem)
    # NOTE: \b around snake_case is safe; around camel-case, Python's \b
    # treats the boundary at letter/non-letter transitions, which is fine
    # for capitalised tokens like "NewFooServiceClient".
    patterns = [
        rf"\b{s}_service_addr\b",       # FOO_SERVICE_ADDR env var
        rf"\b{s}_svc_addr\b",           # short form
        rf"\b{s}service_client\b",      # python: foo_service_client? generated
        rf"\b{s}_service_stub\b",       # python generated
        rf"\bnew{s}serviceclient\b",    # Go: NewFooServiceClient
        rf"\b{s}serviceclient\b",       # Java/C#/Python stubs
        rf"\b{s}servicestub\b",         # Python gRPC stubs
    ]
    return re.compile("|".join(patterns), re.IGNORECASE)


_GENERATED_STUB_PATTERNS = (
    "_pb2_grpc.py", "_pb2.py",    # Python gRPC / protobuf generated code
    ".pb.go",                     # Go protobuf
    ".pb.gw.go",                  # Go gRPC-gateway
    "_grpc.pb.go",                # Go gRPC
    ".grpc.pb.cc", ".grpc.pb.h",  # C++ gRPC
    "GrpcClient.cs",              # C# generated stubs (rough)
)


def _is_generated_stub(pf: ParsedFile) -> bool:
    """Generated protobuf/gRPC files embed *every* service's stub, which would
    create false edges from the owning service to every other service. Skip
    them for runtime-edge detection (they remain indexed for RAG/chat)."""
    p = pf.relative_path.lower()
    return any(p.endswith(suf) for suf in _GENERATED_STUB_PATTERNS)


def _detect_runtime_edges(
    parsed: list[ParsedFile],
) -> dict[tuple[str, str], int]:
    """Scan sources for runtime (gRPC / env-var) edges between services.

    Returns {(caller_service, callee_service): match_count}.
    """
    services = {pf.service for pf in parsed if pf.service}
    regexes: dict[str, re.Pattern] = {}
    for svc in services:
        r = _build_runtime_regex(svc)
        if r is not None:
            regexes[svc] = r

    edges: dict[tuple[str, str], int] = defaultdict(int)
    for pf in parsed:
        if not pf.source:
            continue
        if _is_generated_stub(pf):
            continue
        for callee, rx in regexes.items():
            if callee == pf.service:
                continue
            n = len(rx.findall(pf.source))
            if n:
                edges[(pf.service, callee)] += n
    return edges


# Language source-file extensions we might see at the *tail* of an import
# path. JS/TS relative imports commonly include the extension
# (``./utils.ts``), and some build systems emit fully-qualified relative
# paths. We strip before matching so a JS import of ``./foo.ts`` can still
# resolve to a file-key of ``foo``.
_IMPORT_EXTS = (
    ".py", ".pyi", ".pyx",
    ".js", ".jsx", ".mjs", ".cjs",
    ".ts", ".tsx",
    ".go",
    ".java",
    ".cs",
)


def _strip_import_ext(s: str) -> str:
    """Strip a trailing language extension if present. Case-insensitive."""
    low = s.lower()
    for ext in _IMPORT_EXTS:
        if low.endswith(ext):
            return s[: -len(ext)]
    return s


def _dots(s: str) -> str:
    """Normalize any path separators to dots, collapse runs of dots, trim.

    Used so that ``github.com/foo/cart/bar`` and ``foo.bar.cart.bar`` and
    ``foo/bar/cart/bar`` all end up as the same dotted key before we try
    prefix/suffix matching against ``files_by_module``.
    """
    s = s.replace("\\", ".").replace("/", ".")
    while ".." in s:
        s = s.replace("..", ".")
    return s.strip(".")


def _resolve_relative_import(imp: str, importer_rel_path: str) -> str | None:
    """Resolve a JS/TS/Python-style relative import against the importer.

    ``./utils``   from ``src/foo/bar.ts`` -> ``src/foo/utils``
    ``../x/y``    from ``src/foo/bar.ts`` -> ``src/x/y``
    ``..``        from ``src/foo/bar.ts`` -> ``src``

    Returns a POSIX-style path string, or None if ``imp`` isn't relative.
    We do the traversal ourselves (no filesystem access) so this works on
    paths that may not exist on disk during indexing.
    """
    s = imp.strip().strip("'\"")
    if not s.startswith("."):
        return None
    importer_dir = str(Path(importer_rel_path).parent).replace("\\", "/")
    # Strip the leading "./" so the join doesn't double up; "../" stays
    # as a directive for the resolver loop below.
    joined = (importer_dir + "/" + s.replace("\\", "/")) if importer_dir not in ("", ".") else s
    out: list[str] = []
    for p in joined.split("/"):
        if p in ("", "."):
            continue
        if p == "..":
            if out:
                out.pop()
        else:
            out.append(p)
    return "/".join(out) if out else None


def _path_to_service(
    import_path: str,
    files_by_module: dict[str, str],
    importer_rel_path: str | None = None,
) -> str | None:
    """Best-effort: resolve an import string to the service it points to.

    The incoming ``import_path`` can be any of:

      - Python/Java dotted module   (``foo.bar.baz``)
      - JS/TS bare specifier         (``express``, ``lodash/get``)
      - JS/TS relative specifier     (``./utils``, ``../lib/x.ts``)
      - Go import path               (``github.com/org/pkg/sub``)
      - C# using directive           (``Microsoft.Extensions.Logging``)

    All are normalized to a dotted key, then matched against
    ``files_by_module`` with two strategies:

    1. Progressive-prefix match (``foo.bar.baz -> foo.bar -> foo``). Works
       when the import is already root-relative, e.g. ``from utils import x``
       in a repo indexed at its own root.
    2. Progressive leading-trim (``foo.bar.baz -> bar.baz -> baz``). Required
       when the import is fully-qualified against the package name and the
       repo is indexed *inside* that package (classic Go layout, or a library
       whose import path is ``langchain_core.runnables`` while our keys are
       ``runnables.*``).

    Suffix matching can cause false positives (``typing.utils`` matching a
    local ``utils`` service). It's gated on prefix matching having failed.
    """
    if not import_path:
        return None

    # Step 1: resolve relative imports using the importer's directory. Must
    # happen first so ``./foo`` turns into a real module path before anyone
    # tries to split-on-dots on it (which would just produce ``['', 'foo']``).
    s = import_path.strip().strip("'\"")
    if importer_rel_path and s.startswith("."):
        resolved = _resolve_relative_import(s, importer_rel_path)
        if resolved:
            s = resolved

    # Step 2: strip a trailing source-file extension.
    s = _strip_import_ext(s)

    # Step 3: normalize separators (/, \) to dots.
    s = _dots(s)
    if not s:
        return None
    parts = s.split(".")

    # Strategy 1: progressive prefix (root-relative imports).
    for i in range(len(parts), 0, -1):
        key = ".".join(parts[:i])
        if key in files_by_module:
            return files_by_module[key]

    # Strategy 2: directory imports — when the import points at a directory
    # rather than a file (common in JS/TS: ``import X from "./auth"`` is
    # really ``./auth/index.ts`` or any re-export from files under ``auth/``).
    # Try ``<import>.index`` first; then fall back to any module whose key
    # has ``<import>`` as a dotted prefix, returning that file's service.
    idx_key = ".".join(parts) + ".index"
    if idx_key in files_by_module:
        return files_by_module[idx_key]
    prefix = ".".join(parts) + "."
    for k, v in files_by_module.items():
        if k.startswith(prefix):
            return v

    # Strategy 3: progressive leading-trim (absolute imports against the
    # package root). Try removing 1..n-1 leading components.
    for i in range(1, len(parts)):
        trimmed = parts[i:]
        # For each trim level, also walk down to shorter prefixes so
        # ``pkg.sub.mod.Symbol`` -> ``sub.mod.Symbol`` -> ``sub.mod`` -> ``sub``.
        for j in range(len(trimmed), 0, -1):
            key = ".".join(trimmed[:j])
            if key in files_by_module:
                return files_by_module[key]
    return None


def build_graph(parsed: Iterable[ParsedFile]) -> nx.DiGraph:
    """Build a service-level directed graph.

    Edge ``A -> B`` means "service A imports from a module owned by service B".
    Edge weight is the count of such imports.
    """
    parsed_list = list(parsed)

    # Build a lookup: module path -> service. We index each file under *every*
    # common prefix variant so imports written against any convention can
    # resolve. A file at ``src/cart/handler.go`` gets indexed as:
    #   - "src.cart.handler"   (raw, in case imports include "src/")
    #   - "cart.handler"       (src/ stripped — Online Boutique convention)
    #   - "handler"            (last segment — ultra-short same-dir imports)
    # Extensions are stripped from the last part across all languages so a
    # JS/TS/Go file doesn't end up keyed as "cart.handler.go".
    #
    # ``setdefault`` keeps the first service that claims a key, so if two
    # files collide on a short-key variant we don't silently overwrite.
    _PREFIX_STRIPS = ("src", "app", "lib", "internal", "pkg")
    files_by_module: dict[str, str] = {}
    for pf in parsed_list:
        rel = Path(pf.relative_path)
        parts = list(rel.parts)
        if not parts:
            continue
        variants: list[list[str]] = [list(parts)]
        if parts[0].lower() in _PREFIX_STRIPS and len(parts) > 1:
            variants.append(parts[1:])
        for v in variants:
            v = list(v)
            v[-1] = _strip_import_ext(v[-1])
            module = ".".join(p for p in v if p)
            if module:
                files_by_module.setdefault(module, pf.service)

    g = nx.DiGraph()
    # Nodes: every service we saw, with a file/symbol count
    svc_files: dict[str, int] = defaultdict(int)
    svc_symbols: dict[str, int] = defaultdict(int)
    for pf in parsed_list:
        svc_files[pf.service] += 1
        svc_symbols[pf.service] += len(pf.symbols)

    for svc, nfiles in svc_files.items():
        g.add_node(svc, files=nfiles, symbols=svc_symbols[svc])

    # Edges — two sources:
    #  1. Source-level imports resolved to owning services (same-language only)
    #  2. Runtime/gRPC references detected by regex on source text
    # Keyed on (src, dst), values tag which edge "kind" produced the match so
    # the UI can distinguish import edges from runtime edges later if it wants.
    edge_import: dict[tuple[str, str], int] = defaultdict(int)
    for pf in parsed_list:
        for imp in pf.imports:
            # Pass importer's rel path so relative specifiers (./x, ../y)
            # from JS/TS (and Python intra-package imports) can be resolved
            # against the importer's directory before matching.
            target_svc = _path_to_service(imp, files_by_module, importer_rel_path=pf.relative_path)
            if target_svc and target_svc != pf.service:
                edge_import[(pf.service, target_svc)] += 1

    edge_runtime = _detect_runtime_edges(parsed_list)

    all_pairs = set(edge_import) | set(edge_runtime)
    for (a, b) in all_pairs:
        imp_w = edge_import.get((a, b), 0)
        rt_w = edge_runtime.get((a, b), 0)
        # Combine for the UI's thickness calc; keep the decomposition as
        # attributes so we can label edges later.
        g.add_edge(
            a, b,
            weight=imp_w + rt_w,
            import_count=imp_w,
            runtime_count=rt_w,
            kind=("runtime" if imp_w == 0 else ("import" if rt_w == 0 else "mixed")),
        )

    return g


def service_summary(g: nx.DiGraph) -> list[dict]:
    """Human-readable summary rows for the CLI / API."""
    rows: list[dict] = []
    for node in g.nodes():
        out_edges = list(g.out_edges(node, data=True))
        in_edges = list(g.in_edges(node, data=True))
        rows.append({
            "service": node,
            "files": g.nodes[node].get("files", 0),
            "symbols": g.nodes[node].get("symbols", 0),
            "depends_on": sorted(v for _, v, _ in out_edges),
            "depended_on_by": sorted(u for u, _, _ in in_edges),
            "fan_out": len(out_edges),
            "fan_in": len(in_edges),
        })
    rows.sort(key=lambda r: (-r["fan_in"], r["service"]))
    return rows


def find_cycle_edges(g: nx.DiGraph) -> set[tuple[str, str]]:
    """Return the set of edges that participate in at least one simple cycle.

    Used by the UI to color cycle edges red — the "architectural red flag"
    moment in Segment 4 of the talk. We iterate simple cycles (each is a
    list of nodes [A, B, C] meaning A->B->C->A) and collect the edges.

    For a typical service-level graph (dozens of nodes) this is cheap.
    Guarded against pathologically dense graphs by capping cycle enumeration.
    """
    cycle_edges: set[tuple[str, str]] = set()
    CYCLE_CAP = 500  # protect against exponential blowup on pathological graphs
    try:
        for i, cycle in enumerate(nx.simple_cycles(g)):
            if i >= CYCLE_CAP:
                break
            # cycle is a list of nodes; edges wrap around
            for a, b in zip(cycle, cycle[1:] + cycle[:1]):
                if g.has_edge(a, b):
                    cycle_edges.add((a, b))
    except nx.NetworkXNoCycle:
        pass
    return cycle_edges


def export_graphml(g: nx.DiGraph, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    nx.write_graphml(g, path)
    return path
