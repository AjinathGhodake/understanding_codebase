"""Typer CLI — useful for Day 1-3 iteration and as a live-demo fallback.

Commands:
    codebase-rag index [--repo PATH] [--reset]
    codebase-rag ask "your question"
    codebase-rag graph
    codebase-rag health
"""
from __future__ import annotations

import typer
from rich import print as rprint
from rich.table import Table

from .config import settings
from .services import index_repo
from .rag import build_default_engine
from .graph import build_graph, service_summary
from .services.indexer import get_parsed_files


app = typer.Typer(help="AI-Powered Codebase Understanding — CLI")


@app.command()
def health() -> None:
    """Show provider mode + configured models."""
    rprint({
        "provider_mode": settings.provider_mode,
        "embed_model": settings.embed_model if not settings.use_stub else "stub-hash-v1",
        "llm_model": settings.llm_model if not settings.use_stub else "stub-llm-v1",
        "chroma_path": str(settings.chroma_path),
        "target_repo": str(settings.target_repo_path),
    })


@app.command("index")
def cmd_index(
    repo: str | None = typer.Option(None, help="Repo path to index."),
    reset: bool = typer.Option(False, help="Clear collection first."),
) -> None:
    """Parse + chunk + embed + upsert into ChromaDB."""
    report = index_repo(repo_path=repo, reset=reset)
    rprint(report.to_dict())


@app.command("ask")
def cmd_ask(
    question: str = typer.Argument(..., help="Natural-language question."),
    top_k: int = typer.Option(6),
    service: str | None = typer.Option(None, help="Restrict to one service."),
) -> None:
    """Run a RAG query against the indexed codebase."""
    engine = build_default_engine()
    ans = engine.ask(question, top_k=top_k, service_filter=service)
    rprint(ans.render())


@app.command("graph")
def cmd_graph() -> None:
    """Print the service dependency summary."""
    parsed = get_parsed_files()
    g = build_graph(parsed)
    rows = service_summary(g)

    table = Table(title="Service Dependency Summary")
    for col in ["service", "files", "symbols", "fan_in", "fan_out", "depends_on"]:
        table.add_column(col)
    for r in rows:
        table.add_row(
            r["service"],
            str(r["files"]),
            str(r["symbols"]),
            str(r["fan_in"]),
            str(r["fan_out"]),
            ", ".join(r["depends_on"]) or "-",
        )
    rprint(table)


@app.command("export-graph")
def cmd_export_graph(
    out: str = typer.Option("./data/graph.graphml", help="Output GraphML path."),
) -> None:
    """Export the service graph as GraphML (for Gephi / draw.io)."""
    from .graph import export_graphml
    parsed = get_parsed_files()
    g = build_graph(parsed)
    path = export_graphml(g, out)
    rprint(f"[green]Wrote[/green] {path}")


if __name__ == "__main__":
    app()
