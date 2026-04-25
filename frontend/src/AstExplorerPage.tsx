/**
 * AstExplorerPage — full-page AST explorer.
 *
 * Layout:
 *   ┌──────────────────────────────────────────────────────────────┐
 *   │ ← Back                 AST Tree Explorer             [meta]  │   top bar
 *   ├────────────┬─────────────────────────────────────────────────┤
 *   │ Filters    │                                                 │
 *   │ Files (N)  │    Tree canvas  ⇄  [source panel when drilled]  │
 *   │  - file 1  │                                                 │
 *   │  - file 2  │                                                 │
 *   │    ...     │                                                 │
 *   └────────────┴─────────────────────────────────────────────────┘
 *
 * All state lives in App.tsx (so switching views preserves it). This
 * component is purely presentational + wires click events up to callbacks.
 */
import type {
  AstFileRow,
  AstSourceResponse,
  AstTreeNode,
  AstTreeResponse,
} from "./api";
import { AstTreeView } from "./AstTreeView";
import { AstSourceView } from "./AstSourceView";

type Props = {
  // --- navigation ---
  onBack: () => void;
  // --- file list & filters ---
  files: AstFileRow[];
  filteredFiles: AstFileRow[];
  serviceOptions: string[];
  languageOptions: string[];
  serviceFilter: string;
  langFilter: string;
  setServiceFilter: (v: string) => void;
  setLangFilter: (v: string) => void;
  selectedFile: string;
  onPickFile: (relPath: string) => void;
  onLoadFiles: () => void;
  loadingFile: string | null;
  busy: boolean;
  // --- tree + drill-down ---
  tree: AstTreeResponse | null;
  selectedNode: AstTreeNode | null;
  source: AstSourceResponse | null;
  sourceLoading: boolean;
  sourceError: string | null;
  onDrillDown: (node: AstTreeNode) => void;
  onCloseDrillDown: () => void;
  error: string | null;
};

// Short label for the language column in the file list.
function langBadge(lang: string): string {
  switch (lang) {
    case "python":      return "py";
    case "javascript":  return "js";
    case "typescript":  return "ts";
    case "java":        return "java";
    case "go":          return "go";
    case "c_sharp":     return "cs";
    default:            return lang.slice(0, 4);
  }
}

export function AstExplorerPage(props: Props) {
  const {
    onBack,
    files,
    filteredFiles,
    serviceOptions,
    languageOptions,
    serviceFilter,
    langFilter,
    setServiceFilter,
    setLangFilter,
    selectedFile,
    onPickFile,
    onLoadFiles,
    loadingFile,
    busy,
    tree,
    selectedNode,
    source,
    sourceLoading,
    sourceError,
    onDrillDown,
    onCloseDrillDown,
    error,
  } = props;

  return (
    <div className="ast-page">
      <header className="ast-page-header">
        <div className="ast-page-title">
          <button
            className="secondary ast-back"
            onClick={onBack}
            aria-label="Back to main"
          >
            ← Back
          </button>
          <div>
            <h1>AST Tree Explorer</h1>
            <div className="sub">
              Drill into any module, class, or function to see its source.
            </div>
          </div>
        </div>
        <div className="ast-page-meta">
          {tree && (
            <>
              <span className="pill">{tree.language}</span>
              <span className="pill">{tree.service}</span>
              {tree.truncated && (
                <span className="pill" style={{ color: "#ff5470", borderColor: "#5e2a2a" }}>
                  truncated at {tree.max_nodes}
                </span>
              )}
            </>
          )}
          <button
            className="secondary"
            onClick={onLoadFiles}
            disabled={busy}
            style={{ fontSize: 11, padding: "6px 12px" }}
          >
            {files.length > 0 ? "Refresh files" : "Load files"}
          </button>
        </div>
      </header>

      {error && <div className="error" style={{ margin: "0 16px 12px" }}>{error}</div>}

      <div className="ast-page-body">
        {/* LEFT: file browser sidebar */}
        <aside className="ast-sidebar">
          <div className="ast-sidebar-filters">
            <label className="kv">
              Service
              <select
                value={serviceFilter}
                onChange={(e) => setServiceFilter(e.target.value)}
              >
                <option value="">All services</option>
                {serviceOptions.map((s) => (
                  <option key={s} value={s}>{s}</option>
                ))}
              </select>
            </label>
            <label className="kv">
              Language
              <select
                value={langFilter}
                onChange={(e) => setLangFilter(e.target.value)}
              >
                <option value="">All languages</option>
                {languageOptions.map((l) => (
                  <option key={l} value={l}>{l}</option>
                ))}
              </select>
            </label>
          </div>

          <div className="ast-sidebar-heading">
            Files{" "}
            <span className="kv">
              ({filteredFiles.length}
              {filteredFiles.length !== files.length && ` of ${files.length}`})
            </span>
          </div>

          {files.length === 0 ? (
            <div className="kv" style={{ padding: 14 }}>
              Click <b>Load files</b> to fetch parsed files from the indexer.
              Re-index the repo first if nothing shows up.
            </div>
          ) : filteredFiles.length === 0 ? (
            <div className="kv" style={{ padding: 14 }}>
              No files match the current filters.
            </div>
          ) : (
            <ul className="ast-file-list">
              {filteredFiles.map((f) => {
                const isActive = selectedFile === f.relative_path;
                const isLoading = loadingFile === f.relative_path;
                return (
                  <li
                    key={f.relative_path}
                    className={`ast-file-item${isActive ? " active" : ""}`}
                    onClick={() => onPickFile(f.relative_path)}
                    title={f.relative_path}
                  >
                    <span className={`ast-lang-badge lang-${f.language}`}>
                      {langBadge(f.language)}
                    </span>
                    <div className="ast-file-meta">
                      <div className="ast-file-path">{f.relative_path}</div>
                      <div className="ast-file-sub">
                        {f.service} · {f.symbol_count} sym
                        {isLoading && " · parsing…"}
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}
        </aside>

        {/* MAIN: tree + optional drill-down source */}
        <main
          className={`ast-main${selectedNode ? " ast-main--split" : ""}`}
        >
          {tree ? (
            <>
              <div className="ast-main-tree">
                <AstTreeView
                  tree={tree}
                  selectedNodeId={selectedNode?.id ?? null}
                  onSelectNode={onDrillDown}
                />
                <div className="kv ast-main-footer">
                  <b>{tree.file}</b>
                  {" · click module / class / function to view its source · "}
                  click other nodes to collapse
                </div>
              </div>
              {selectedNode && (
                <div className="ast-main-source">
                  <AstSourceView
                    node={selectedNode}
                    source={source}
                    loading={sourceLoading}
                    error={sourceError}
                    onClose={onCloseDrillDown}
                  />
                </div>
              )}
            </>
          ) : (
            <div className="ast-empty">
              <div className="ast-empty-title">
                Pick a file from the left to render its AST.
              </div>
              <div className="kv" style={{ maxWidth: 560 }}>
                Each file is parsed into a pruned tree showing only structurally
                meaningful nodes — modules, classes, functions, imports, and
                control-flow statements. Click a class or function in the tree
                to open its source here.
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
