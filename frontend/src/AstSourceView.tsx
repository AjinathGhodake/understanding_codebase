/**
 * AstSourceView — renders a single AST node's source body with a line-number
 * gutter. Fed from /api/ast/source when the user drills into a module, class,
 * or function node in the AST tree view.
 *
 * Kept intentionally simple — no syntax highlighting library, just monospace
 * text in the same visual style as the existing chat sources panel. If we
 * later want highlighting, swap the <pre> for a Prism/Shiki renderer.
 */
import type { AstSourceResponse, AstTreeNode } from "./api";

type Props = {
  /** The node the user drilled into. Used for the header label. */
  node: AstTreeNode | null;
  /** Source slice returned by /api/ast/source, or null while loading. */
  source: AstSourceResponse | null;
  /** True while the fetch is in flight. */
  loading: boolean;
  /** Error string if the fetch failed. */
  error: string | null;
  /** Called when the user closes the panel. */
  onClose: () => void;
};

export function AstSourceView({ node, source, loading, error, onClose }: Props) {
  if (!node) return null;

  const startLine = source?.start_line ?? node.line ?? 1;
  // Pre-compute line gutter width — number of digits in the largest line num
  // so narrow files don't get extra padding and huge files don't wrap.
  const endLine = source?.end_line ?? node.end_line ?? startLine;
  const gutterWidth = Math.max(2, String(endLine).length);

  return (
    <div className="ast-source-panel">
      <div className="ast-source-header">
        <div className="ast-source-title">
          <span className="ast-source-kind" data-kind={node.kind}>{node.kind}</span>
          <span className="ast-source-name" title={node.name}>{node.name}</span>
          {source && (
            <span className="ast-source-meta">
              L{source.start_line}–{source.end_line} of {source.total_lines}
            </span>
          )}
        </div>
        <button
          className="secondary"
          onClick={onClose}
          style={{ fontSize: 11, padding: "4px 10px" }}
        >
          Close ✕
        </button>
      </div>
      {loading ? (
        <div className="kv" style={{ padding: 14 }}>Loading source…</div>
      ) : error ? (
        <div className="error" style={{ margin: 10 }}>{error}</div>
      ) : source ? (
        <div className="ast-source-body">
          <pre className="ast-source-code">
            {source.source.split("\n").map((line, i) => {
              const lineNo = startLine + i;
              return (
                <div key={i} className="ast-source-line">
                  <span
                    className="ast-source-gutter"
                    style={{ minWidth: `${gutterWidth}ch` }}
                  >
                    {lineNo}
                  </span>
                  <span className="ast-source-text">{line || " "}</span>
                </div>
              );
            })}
          </pre>
        </div>
      ) : (
        <div className="kv" style={{ padding: 14 }}>
          Click a module / class / function node in the tree to see its source here.
        </div>
      )}
    </div>
  );
}
