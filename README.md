# AI-Powered Codebase Understanding

> **Google for your codebase.** Ask in plain English, get a precise, grounded answer with code references.

This is the reference implementation for the AgentCamp Pune 2026 talk
*"AI-Powered Codebase Understanding: AST + LLM for Service Dependency Mapping"*.
It pairs **AST parsing** with **vector embeddings** and **retrieval-augmented
generation (RAG)** to make a multi-service codebase queryable in natural
language — without scrolling, without grepping, without pestering the senior
engineer who wrote it three years ago.

The default demo target is Google's [Online Boutique](https://github.com/GoogleCloudPlatform/microservices-demo)
(11 polyglot microservices), but the indexer works on any Python / Go / Java /
JS / TS / C# repo.

---

## Why this exists

Studies put developers at **~58 % of their day just understanding existing
code** rather than writing new code. On a 40-service polyglot project that
number is conservative.

| Without AI tooling                                | With this tool                                |
|---------------------------------------------------|-----------------------------------------------|
| 2–3 weeks to onboard onto a new repo              | A few hours — ask the codebase directly       |
| Grep across files, read each match, guess intent  | One natural-language query, grounded answer   |
| Manual, always-stale dependency diagrams          | Auto-generated graph from AST + runtime hints |
| "Ask the senior engineer" bottleneck              | Senior engineer time freed for actual work    |

> *Grep tells you where text appears. AST tells you what the code actually does.*

---

## What's inside

```
codebase-rag/
├── backend/                FastAPI + Typer CLI, managed by uv
│   ├── app/
│   │   ├── main.py         FastAPI entrypoint
│   │   ├── cli.py          Typer CLI (live-demo fallback)
│   │   ├── config.py       Settings (PROVIDER_MODE switch)
│   │   ├── api/            Pydantic schemas + routers
│   │   ├── ast_parser/     Python ast + tree-sitter (Go/Java/JS/TS/C#)
│   │   ├── chunking/       Symbol-level code chunking
│   │   ├── embeddings/     stub | local (bge-small) | bedrock (Titan v2)
│   │   ├── llm/            stub | local (Ollama) | bedrock (Claude 3.5)
│   │   ├── vectorstore/    ChromaDB wrapper
│   │   ├── graph/          NetworkX service dep graph (imports + runtime)
│   │   ├── rag/            Retrieval, prompt build, answer
│   │   └── services/       index_repo orchestration
│   ├── scripts/clone_repo.sh
│   ├── pyproject.toml
│   └── tests/
├── frontend/               Vite + React + TypeScript
│   └── src/
│       ├── App.tsx                  Query UI + sources panel
│       ├── DependencyGraphView.tsx  React Flow service graph
│       ├── AstExplorerPage.tsx      AST viewer
│       └── api.ts
└── .env.example
```

---

## Architecture

```
              ┌──────────────────────────────────────────┐
              │          Target repo (any language)      │
              └──────────────────┬───────────────────────┘
                                 │
                ┌────────────────▼─────────────────┐
                │ 1. AST PARSING                   │
                │    Python ast + tree-sitter      │
                │    → functions, classes, imports │
                └────────────────┬─────────────────┘
                                 │
        ┌────────────────────────┼────────────────────────┐
        ▼                        ▼                        ▼
┌────────────────┐      ┌──────────────────┐    ┌──────────────────┐
│ 2. DEP GRAPH   │      │ 3. CHUNKS        │    │  Service-level   │
│    NetworkX    │      │  (per symbol +   │    │  metadata        │
│    fan-in/out, │      │   metadata)      │    │  (lang, service, │
│    cycles      │      │                  │    │   path, kind)    │
└────────┬───────┘      └────────┬─────────┘    └──────────────────┘
         │                       │
         │              ┌────────▼────────────┐
         │              │ 4. EMBEDDINGS       │
         │              │    bge-small (local)│
         │              │    Titan v2 (AWS)   │
         │              └────────┬────────────┘
         │                       │
         │              ┌────────▼────────────┐
         │              │ 5. VECTOR STORE     │
         │              │    ChromaDB         │
         │              └────────┬────────────┘
         │                       │
         │              ┌────────▼────────────┐         ┌──────────────────┐
         └─────────────►│ 6. RAG PIPELINE     │◄────────┤ User question    │
                        │    retrieve → prompt│         │ ("Which services │
                        │    → LLM            │         │  depend on Cart?")│
                        └────────┬────────────┘         └──────────────────┘
                                 │
                        ┌────────▼────────────┐
                        │ Grounded answer +   │
                        │ code references     │
                        └─────────────────────┘
```

The four building blocks (AST → graph → embeddings → RAG) map 1:1 to the
four segments of the talk.

---

## Prerequisites

- **Python 3.11+**
- [**uv**](https://docs.astral.sh/uv/) — `curl -LsSf https://astral.sh/uv/install.sh | sh`
- **Node 20+** for the frontend
- *(Optional)* AWS credentials with Bedrock access in `us-east-1` for
  cloud-mode demos
- *(Optional)* [Ollama](https://ollama.com) for fully-local mode

---

## Quickstart — stub mode (no AWS, no GPU, no network)

This is the fastest way to see the pipeline end-to-end. All providers are
deterministic stubs, so you can index, query, and inspect the graph without
any external dependencies.

```bash
# 0. Get the code
git clone git@github.com:AjinathGhodake/understanding_codebase.git
cd understanding_codebase

# 1. Clone a target repo to index (defaults to a sparse slice of LangChain)
bash backend/scripts/clone_repo.sh

# 2. Backend deps via uv
cd backend
uv sync
cp ../.env.example ../.env   # default PROVIDER_MODE=stub is fine

# 3. Index the repo
uv run codebase-rag index --reset

# 4. Ask questions from the CLI
uv run codebase-rag ask "Which services depend on the cart service?"
uv run codebase-rag ask "Where is user authentication handled?"

# 5. Or boot the API
uv run uvicorn app.main:app --reload --port 8000
# Swagger UI → http://localhost:8000/docs

# 6. In a second terminal, run the frontend
cd ../frontend
npm install
npm run dev   # → http://localhost:5173
```

The header pill in the UI shows the active `PROVIDER_MODE` and model IDs so
you always know what's running.

---

## Indexing the Online Boutique (the demo target from the talk)

```bash
# Clone the polyglot microservices repo
git clone --depth 1 https://github.com/GoogleCloudPlatform/microservices-demo.git \
  backend/data/microservices-demo

# Point the indexer at it
export TARGET_REPO_PATH="$(pwd)/backend/data/microservices-demo"

# Re-index
cd backend
uv run codebase-rag index --reset
```

The indexer auto-detects per-service language (Python, Go, Java, C#, Node) and
builds a unified graph with both **import-resolved edges** and **runtime
edges** (gRPC stub usage + `*_SERVICE_ADDR` env vars).

---

## Local mode (recommended for live demos — no API keys, no cold start)

Runs entirely on a laptop. Used for the AgentCamp talk on an M2 MacBook
(24 GB RAM).

| Layer       | Model                            | Size    | Notes                                  |
|-------------|----------------------------------|---------|----------------------------------------|
| Embeddings  | `BAAI/bge-small-en-v1.5`         | ~90 MB  | 384-dim, MPS-accelerated, MTEB-strong  |
| LLM         | `qwen2.5-coder:7b` (via Ollama)  | ~4.7 GB | Code-tuned, grounded answers           |

One-time setup:

```bash
# Install Ollama and pull the coder model (do this on real wifi, not conf wifi)
brew install ollama
ollama serve &
ollama pull qwen2.5-coder:7b

# Install local-mode Python deps (torch + sentence-transformers)
cd backend
uv sync --extra local
```

Edit `.env`:

```
PROVIDER_MODE=local
LOCAL_EMBED_MODEL=BAAI/bge-small-en-v1.5
LOCAL_LLM_MODEL=qwen2.5-coder:7b
OLLAMA_BASE_URL=http://localhost:11434
```

Re-index once (embedding dim changes from 1024 → 384):

```bash
uv run codebase-rag index --reset
```

---

## AWS Bedrock mode (production-flavoured)

Edit `.env`:

```
PROVIDER_MODE=bedrock
AWS_REGION=us-east-1
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
BEDROCK_EMBED_MODEL=amazon.titan-embed-text-v2:0
BEDROCK_LLM_MODEL=anthropic.claude-3-5-sonnet-20241022-v2:0
```

Re-index, then query as usual:

```bash
uv run codebase-rag index --reset
uv run codebase-rag ask "What happens when a payment fails?"
```

> In production we'd swap ChromaDB for Postgres + pgvector so we can JOIN
> embedding similarity against service / language / file-type metadata in a
> single query. ChromaDB is great for local demos and ≤ 100 k chunks.

---

## API reference

| Method | Path                  | Body / Params                                    | Notes                                |
|--------|-----------------------|--------------------------------------------------|--------------------------------------|
| GET    | `/health`             | —                                                | Active provider mode + model IDs     |
| POST   | `/api/index`          | `{ repo_path?, reset? }`                         | Parse → embed → upsert               |
| POST   | `/api/query`          | `{ question, top_k?, service_filter? }`          | RAG answer + sources + retrieved IDs |
| GET    | `/api/graph`          | —                                                | Service dep graph (nodes + edges)    |
| GET    | `/api/ast/{file}`     | —                                                | Per-file AST viewer (frontend)       |

Swagger UI: `http://localhost:8000/docs`.

---

## Frontend features

- **Query box** with grounded answer + clickable source list
- **Service dependency graph** rendered with React Flow
  - Nodes sized by fan-in (how many services depend on this one)
  - Edges weighted by import count
  - Cycle edges drawn red and animated — instant architectural smell
- **AST explorer** — paste a file path, see its parsed tree side-by-side with
  the source

---

## How this maps to the talk

| Segment                          | Code                                                 |
|----------------------------------|------------------------------------------------------|
| 3. AST Parsing                   | `backend/app/ast_parser/python_parser.py`            |
| 3. AST (multi-language)          | `backend/app/ast_parser/tree_sitter_parser.py`       |
| 4. Dependency Graph              | `backend/app/graph/dependency_graph.py`              |
| 5. Embeddings — Bedrock Titan v2 | `backend/app/embeddings/bedrock.py` *(slide snippet)*|
| 5. Embeddings — local (bge)      | `backend/app/embeddings/local.py`                    |
| 6. RAG pipeline                  | `backend/app/rag/query_engine.py`                    |
| 6. LLM — Bedrock Claude 3.5      | `backend/app/llm/bedrock.py`                         |
| 6. LLM — local (Ollama)          | `backend/app/llm/local.py`                           |
| Indexing orchestration           | `backend/app/services/indexer.py`                    |

---

## Production lessons (from building this)

1. **Chunking strategy beats model choice.** Symbol-level chunks (one function
   or class per chunk, plus class context) outperform fixed-size windows by a
   wide margin on code retrieval.
2. **Metadata filtering matters.** Pre-filtering by service / language /
   file-kind before semantic search dramatically improves both accuracy and
   latency.
3. **Index in CI.** Treat the embedding store like a build artifact — refresh
   it on every push to `main`, not on demand.
4. **Combine graph traversal with semantic search.** "Find code semantically
   similar to X *and* reachable from service Y" answers questions neither
   approach can answer alone.
5. **Detect runtime edges, not just imports.** In gRPC-heavy polyglot repos,
   the import graph misses ~half of real service-to-service edges. Look for
   stub instantiations + `*_SERVICE_ADDR` env vars.

---

## Roadmap

- [ ] Postgres + pgvector backend (drop-in via `VectorStore` interface)
- [ ] GitHub Actions workflow that re-indexes on push
- [ ] Per-PR impact analysis: "Which services break if this PR merges?"
- [ ] Streaming answers in the UI
- [ ] More language support via tree-sitter (Rust, Kotlin, Scala)

---

## License

MIT — see [LICENSE](LICENSE).

## Acknowledgements

- [AgentCamp Pune 2026](https://agentcamp.in) — the spark for this build
- [Google Online Boutique](https://github.com/GoogleCloudPlatform/microservices-demo) — the demo target
- [tree-sitter](https://tree-sitter.github.io/), [ChromaDB](https://www.trychroma.com/),
  [LangChain](https://python.langchain.com/) — the open-source bricks underneath

---

*Built by [Ajinath Ghodake](https://www.linkedin.com/in/ajinath-ghodake) — Engineering Manager @ [Coditas](https://coditas.com).*
