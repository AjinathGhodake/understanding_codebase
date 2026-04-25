"""GET /graph endpoint — service dependency graph (Segment 4 visual)."""
from __future__ import annotations

from fastapi import APIRouter

from ..graph import build_graph, find_cycle_edges, service_summary
from ..services.indexer import get_parsed_files
from .schemas import GraphEdge, GraphResponse, ServiceRow

router = APIRouter(tags=["graph"])


@router.get("/graph", response_model=GraphResponse)
def graph() -> GraphResponse:
    parsed = get_parsed_files()
    g = build_graph(parsed)
    cycle_edges = find_cycle_edges(g)

    nodes = [ServiceRow(**row) for row in service_summary(g)]
    edges = [
        GraphEdge(
            source=u,
            target=v,
            weight=int(d.get("weight", 1)),
            is_cycle=(u, v) in cycle_edges,
        )
        for u, v, d in g.edges(data=True)
    ]
    return GraphResponse(nodes=nodes, edges=edges)
