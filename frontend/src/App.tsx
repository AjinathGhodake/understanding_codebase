import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import {
  api,
  type AstFileRow,
  type AstSourceResponse,
  type AstTreeNode,
  type AstTreeResponse,
  type GraphResponse,
  type Health,
  type IndexResponse,
  type SourceChunk,
} from "./api";
import { DependencyGraphView } from "./DependencyGraphView";
import { AstExplorerPage } from "./AstExplorerPage";

// Top-level "page" the user is looking at. The main view has the chat +
// dependency graph; "ast" is the full-page AST explorer. We keep it a simple
// state toggle rather than adding a router — one route is overkill.
type View = "main" | "ast";

const SAMPLE_QUESTIONS = [
  "Which services depend on the Payment Service?",
  "Where is user authentication handled?",
  "What happens when a payment fails?",
  "Which service should I modify to add a new notification type?",
];

export function App() {
  const [view, setView] = useState<View>("main");
  const [health, setHealth] = useState<Health | null>(null);

  // Ref on the top app <header> so we can measure its real rendered height
  // and push a CSS variable (``--app-header-bottom``) to the document root.
  // The AST Explorer overlay (``position: fixed``) reads this variable to
  // place its top edge *exactly* at the header's bottom border — previously
  // it used a hardcoded 62px offset that clipped the subtitle.
  const headerRef = useRef<HTMLElement>(null);
  useLayoutEffect(() => {
    const el = headerRef.current;
    if (!el) return;
    const update = () => {
      const bottom = Math.round(el.getBoundingClientRect().bottom);
      document.documentElement.style.setProperty("--app-header-bottom", `${bottom}px`);
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    window.addEventListener("resize", update);
    return () => {
      ro.disconnect();
      window.removeEventListener("resize", update);
    };
  }, []);
  const [question, setQuestion] = useState(SAMPLE_QUESTIONS[0]);
  const [serviceFilter, setServiceFilter] = useState<string>("");
  const [topK, setTopK] = useState(6);

  // Streaming answer state: tokens accumulate live; sources arrive in one shot.
  const [answerText, setAnswerText] = useState<string>("");
  const [answerQuestion, setAnswerQuestion] = useState<string>("");
  const [sources, setSources] = useState<SourceChunk[]>([]);
  const [streaming, setStreaming] = useState(false);

  const [graph, setGraph] = useState<GraphResponse | null>(null);
  const [showGraphTable, setShowGraphTable] = useState(false);
  const [lastIndex, setLastIndex] = useState<IndexResponse | null>(null);

  // AST tree panel state. Files come from /api/ast/files (populated by the
  // indexer's cached parse). The tree is loaded lazily when a file is picked.
  const [astFiles, setAstFiles] = useState<AstFileRow[]>([]);
  const [astServiceFilter, setAstServiceFilter] = useState<string>("");
  const [astLangFilter, setAstLangFilter] = useState<string>("");
  const [astSelectedFile, setAstSelectedFile] = useState<string>("");
  const [astTree, setAstTree] = useState<AstTreeResponse | null>(null);
  const [astLoadingFile, setAstLoadingFile] = useState<string | null>(null);
  // Drill-down panel: user clicked a function/class/module node, we fetched
  // its source slice, and now render it alongside the tree.
  const [astSelectedNode, setAstSelectedNode] = useState<AstTreeNode | null>(null);
  const [astSource, setAstSource] = useState<AstSourceResponse | null>(null);
  const [astSourceLoading, setAstSourceLoading] = useState(false);
  const [astSourceError, setAstSourceError] = useState<string | null>(null);

  const questionRef = useRef<HTMLTextAreaElement>(null);

  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  // Accumulator ref avoids stale-closure issues inside the stream callbacks.
  const tokenBufRef = useRef<string>("");

  useEffect(() => {
    api.health().then(setHealth).catch((e) => setError(String(e)));
  }, []);

  async function run<T>(label: string, p: Promise<T>): Promise<T | null> {
    setBusy(label);
    setError(null);
    try {
      return await p;
    } catch (e: unknown) {
      setError(e instanceof Error ? e.message : String(e));
      return null;
    } finally {
      setBusy(null);
    }
  }

  const onIndex = async () => {
    const r = await run("Indexing", api.index(undefined, true));
    if (r) {
      setLastIndex(r);
      const g = await run("Loading graph", api.graph());
      if (g) setGraph(g);
    }
  };

  const onAsk = async () => {
    // Reset display state and stream fresh.
    setError(null);
    setAnswerText("");
    setSources([]);
    setAnswerQuestion(question);
    tokenBufRef.current = "";
    setStreaming(true);
    setBusy("Asking");
    try {
      await api.queryStream(question, topK, serviceFilter || undefined, {
        onSources: (srcs) => setSources(srcs),
        onToken: (t) => {
          tokenBufRef.current += t;
          // Batch state updates via the ref so we don't spam React with a
          // setState per token — we just re-read the buffer.
          setAnswerText(tokenBufRef.current);
        },
        onError: (msg) => setError(msg),
        onDone: () => {},
      });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setStreaming(false);
      setBusy(null);
    }
  };

  const onLoadGraph = async () => {
    const g = await run("Loading graph", api.graph());
    if (g) setGraph(g);
  };

  const onLoadAstFiles = async () => {
    const r = await run("Loading files", api.astFiles());
    if (r) {
      setAstFiles(r.files);
      // Auto-select the first file so the user sees a tree immediately.
      if (!astSelectedFile && r.files.length > 0) {
        const first = r.files[0];
        setAstSelectedFile(first.relative_path);
        loadAstTree(first.relative_path);
      }
    }
  };

  async function loadAstTree(file: string) {
    setAstLoadingFile(file);
    setError(null);
    // Reset the drill-down panel when switching files — the old source would
    // be stale (different file's line numbers) and leaving it up is confusing.
    setAstSelectedNode(null);
    setAstSource(null);
    setAstSourceError(null);
    try {
      const t = await api.astTree(file);
      setAstTree(t);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setAstLoadingFile(null);
    }
  }

  async function onDrillDown(node: AstTreeNode) {
    // Clicked a module/class/function with an end_line. The AstTreeView filters
    // this, so we can trust node.line + node.end_line here — but guard anyway.
    if (!astTree || node.line == null || node.end_line == null) return;
    setAstSelectedNode(node);
    setAstSource(null);
    setAstSourceError(null);
    setAstSourceLoading(true);
    try {
      const s = await api.astSource(astTree.file, node.line, node.end_line);
      setAstSource(s);
    } catch (e) {
      setAstSourceError(e instanceof Error ? e.message : String(e));
    } finally {
      setAstSourceLoading(false);
    }
  }

  const closeDrillDown = () => {
    setAstSelectedNode(null);
    setAstSource(null);
    setAstSourceError(null);
  };

  // Filter the file list client-side based on service + language dropdowns.
  // Faster feedback than round-tripping to the server for each change.
  const filteredAstFiles = useMemo(() => {
    return astFiles.filter((f) => {
      if (astServiceFilter && f.service !== astServiceFilter) return false;
      if (astLangFilter && f.language !== astLangFilter) return false;
      return true;
    });
  }, [astFiles, astServiceFilter, astLangFilter]);

  // Unique service/language lists for the dropdowns.
  const astServiceOptions = useMemo(
    () => Array.from(new Set(astFiles.map((f) => f.service))).sort(),
    [astFiles],
  );
  const astLanguageOptions = useMemo(
    () => Array.from(new Set(astFiles.map((f) => f.language))).sort(),
    [astFiles],
  );

  const onGraphNodeClick = (service: string) => {
    // Clicking a service in the graph pre-fills a question about it AND
    // scopes retrieval to that service via the filter dropdown.
    setQuestion(`Tell me about the ${service} service — what does it do and what does it depend on?`);
    setServiceFilter(service);
    questionRef.current?.focus();
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  return (
    <div className="app">
      <header ref={headerRef} className="app-header">
        <div className="app-header-left">
          <div className="app-header-title">
            <h1>AI-Powered Codebase Understanding</h1>
            <div className="sub">AgentCamp Pune 2026 — AST + RAG on AWS Bedrock</div>
          </div>
          <nav className="view-nav" aria-label="Primary">
            <button
              className={view === "main" ? "active" : ""}
              onClick={() => setView("main")}
            >
              Ask &amp; Graph
            </button>
            <button
              className={view === "ast" ? "active" : ""}
              onClick={() => setView("ast")}
            >
              AST Explorer
            </button>
          </nav>
        </div>
        <div className="app-header-pills">
          {health ? (
            <>
              <span
                className={`pill ${health.provider_mode === "bedrock" ? "bedrock" : "stub"}`}
              >
                {health.provider_mode}
              </span>
              <span className="pill">{health.embedding_model}</span>
              <span className="pill">{health.llm_model}</span>
            </>
          ) : (
            <span className="pill">loading…</span>
          )}
        </div>
      </header>

      {error && view === "main" && (
        <div className="error" style={{ marginBottom: 16 }}>{error}</div>
      )}

      {view === "main" && (
      <>
      <div className="grid">
        <section className="panel">
          <h2>Ask your codebase</h2>
          <textarea
            ref={questionRef}
            className="question"
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="e.g. Which services depend on the Payment Service?"
          />
          <div className="row">
            <select
              value={serviceFilter}
              onChange={(e) => setServiceFilter(e.target.value)}
            >
              <option value="">All services</option>
              {(graph?.nodes ?? []).map((n) => (
                <option key={n.service} value={n.service}>{n.service}</option>
              ))}
            </select>
            <select value={topK} onChange={(e) => setTopK(Number(e.target.value))}>
              {[3, 6, 10, 15].map((k) => (
                <option key={k} value={k}>top-{k}</option>
              ))}
            </select>
            <button onClick={onAsk} disabled={!!busy}>
              {streaming ? "Streaming…" : busy === "Asking" ? "Asking…" : "Ask"}
            </button>
            <button className="secondary" onClick={onIndex} disabled={!!busy}>
              {busy === "Indexing" ? "Indexing…" : "Re-index repo"}
            </button>
          </div>

          <div className="row">
            {SAMPLE_QUESTIONS.map((q) => (
              <button
                key={q}
                className="secondary"
                onClick={() => setQuestion(q)}
                style={{ fontSize: 12, padding: "6px 10px" }}
              >
                {q}
              </button>
            ))}
          </div>

          {lastIndex && (
            <div className="kv" style={{ marginTop: 14 }}>
              Indexed <b>{lastIndex.chunks_indexed}</b> chunks from{" "}
              <b>{lastIndex.files_parsed}</b> files across{" "}
              <b>{lastIndex.services.length}</b> services in{" "}
              <b>{lastIndex.elapsed_seconds}s</b>.
            </div>
          )}
        </section>

        <section className="panel">
          <h2>
            Answer
            {streaming && (
              <span
                className="pill"
                style={{ marginLeft: 8, fontSize: 11, padding: "2px 8px" }}
              >
                streaming…
              </span>
            )}
          </h2>
          {answerQuestion || answerText || sources.length > 0 ? (
            <>
              <div className="answer">
                {answerText}
                {streaming && <span className="caret">▍</span>}
              </div>
              {sources.length > 0 && (
                <>
                  <h2 style={{ marginTop: 18 }}>Sources ({sources.length})</h2>
                  {sources.map((s) => (
                    <div key={s.chunk_id} className="source">
                      <div className="head">
                        <span className="path">
                          {s.service}/{s.relative_path} :: {s.qualname}
                        </span>
                        <span className="dist">
                          L{s.start_line}–{s.end_line}
                          {s.distance != null ? ` · d=${s.distance.toFixed(3)}` : ""}
                        </span>
                      </div>
                      <pre>{s.text.slice(0, 600)}{s.text.length > 600 ? "…" : ""}</pre>
                    </div>
                  ))}
                </>
              )}
            </>
          ) : (
            <div className="kv">Ask a question to see a grounded answer + source chunks.</div>
          )}
        </section>
      </div>

      <section className="panel" style={{ marginTop: 24 }}>
        <h2>
          Service Dependency Graph{" "}
          <button
            className="secondary"
            onClick={onLoadGraph}
            disabled={!!busy}
            style={{ marginLeft: 8, fontSize: 11, padding: "4px 10px" }}
          >
            {graph ? "Refresh" : "Load"}
          </button>
          {graph && (
            <button
              className="secondary"
              onClick={() => setShowGraphTable((v) => !v)}
              style={{ marginLeft: 6, fontSize: 11, padding: "4px 10px" }}
            >
              {showGraphTable ? "Hide data" : "Show data"}
            </button>
          )}
        </h2>
        {graph ? (
          <>
            <DependencyGraphView graph={graph} onNodeClick={onGraphNodeClick} />
            <div className="kv" style={{ marginTop: 10 }}>
              {graph.nodes.length} services · {graph.edges.length} edges
              {graph.edges.some((e) => e.is_cycle) && (
                <>
                  {" · "}
                  <b style={{ color: "#ff5470" }}>
                    {graph.edges.filter((e) => e.is_cycle).length} edges in circular dependency
                  </b>
                </>
              )}
              {" · click any node to ask about it"}
            </div>
            {showGraphTable && (
              <table className="graph-table" style={{ marginTop: 14 }}>
                <thead>
                  <tr>
                    <th>Service</th>
                    <th>Files</th>
                    <th>Symbols</th>
                    <th>Fan-in</th>
                    <th>Fan-out</th>
                    <th>Depends on</th>
                  </tr>
                </thead>
                <tbody>
                  {graph.nodes.map((n) => (
                    <tr key={n.service}>
                      <td><b>{n.service}</b></td>
                      <td>{n.files}</td>
                      <td>{n.symbols}</td>
                      <td>{n.fan_in}</td>
                      <td>{n.fan_out}</td>
                      <td className="kv">{n.depends_on.join(", ") || "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </>
        ) : (
          <div className="kv">Load the graph after indexing the repo.</div>
        )}
      </section>
      </>
      )}

      {view === "ast" && (
        <AstExplorerPage
          onBack={() => setView("main")}
          files={astFiles}
          filteredFiles={filteredAstFiles}
          serviceOptions={astServiceOptions}
          languageOptions={astLanguageOptions}
          serviceFilter={astServiceFilter}
          langFilter={astLangFilter}
          setServiceFilter={setAstServiceFilter}
          setLangFilter={setAstLangFilter}
          selectedFile={astSelectedFile}
          onPickFile={(f) => {
            setAstSelectedFile(f);
            loadAstTree(f);
          }}
          onLoadFiles={onLoadAstFiles}
          loadingFile={astLoadingFile}
          busy={!!busy}
          tree={astTree}
          selectedNode={astSelectedNode}
          source={astSource}
          sourceLoading={astSourceLoading}
          sourceError={astSourceError}
          onDrillDown={onDrillDown}
          onCloseDrillDown={closeDrillDown}
          error={error}
        />
      )}
    </div>
  );
}
