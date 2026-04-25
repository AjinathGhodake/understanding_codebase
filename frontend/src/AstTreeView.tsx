/**
 * AstTreeView — graphical view of a single file's pruned AST.
 *
 * Sister panel to DependencyGraphView, but for *intra-file* structure rather
 * than inter-service dependencies:
 *   - Top-down (TB) dagre layout — trees read naturally root-at-top
 *   - Each node is color-coded by kind (module / class / function / import / ...)
 *   - Expand/collapse by clicking any node with children (≥1 descendant)
 *   - Sibling order is preserved from the backend serializer
 *
 * The backend endpoint (/api/ast/tree) already prunes to structurally
 * meaningful nodes (see tree_serializer.py). We don't re-prune here — we
 * just render what the server sent, with collapse controls for readability
 * on large files.
 */
import { useEffect, useMemo, useState } from "react";
import ReactFlow, {
  Background,
  Controls,
  MiniMap,
  MarkerType,
  type Edge,
  type Node,
} from "reactflow";
import dagre from "@dagrejs/dagre";
import "reactflow/dist/style.css";

import type { AstTreeNode, AstTreeResponse } from "./api";

type Props = {
  tree: AstTreeResponse;
  /**
   * Node whose source is currently showing in the drill-down panel, if any.
   * We use this to render an accent ring around that node.
   */
  selectedNodeId?: string | null;
  /**
   * Fired when the user clicks a drill-downable node (module/class/function).
   * The parent fetches the source via /api/ast/source.
   */
  onSelectNode?: (node: AstTreeNode) => void;
};

// Every structurally meaningful kind the serializer emits. Clicking any of
// these opens the source drawer — even single-line kinds (return / call /
// assign) still show the line of code in the panel so the user always gets
// feedback on a click.
//
// Collapse/expand is a fallback for nodes that happen to have children but
// no known end_line (rare, e.g. synthetic wrapper roots).
const DRILLDOWN_KINDS = new Set([
  "module",
  "class",
  "function",
  "import",
  "if",
  "for",
  "while",
  "try",
  "with",
  "return",
  "raise",
  "call",
  "assign",
]);

// Color per node kind. Keys match the ``kind`` values from the backend
// serializer's keep-lists. Unknown kinds fall back to a neutral grey.
const KIND_STYLES: Record<string, { bg: string; border: string; label: string }> = {
  module:    { bg: "#2b1a3d", border: "#9900e6", label: "module" },
  class:     { bg: "#20324a", border: "#4f9cf9", label: "class" },
  function:  { bg: "#1e3a2a", border: "#6dd38f", label: "function" },
  import:    { bg: "#2d2a1c", border: "#d4c069", label: "import" },
  if:        { bg: "#2a2332", border: "#8a7aa8", label: "if" },
  for:       { bg: "#2a2332", border: "#8a7aa8", label: "for" },
  while:     { bg: "#2a2332", border: "#8a7aa8", label: "while" },
  try:       { bg: "#332526", border: "#d88080", label: "try" },
  with:      { bg: "#2a2332", border: "#8a7aa8", label: "with" },
  return:    { bg: "#1c2a2e", border: "#6da9b8", label: "return" },
  raise:     { bg: "#3a2020", border: "#ff5470", label: "raise" },
  call:      { bg: "#2a2536", border: "#6b5d85", label: "call" },
  assign:    { bg: "#202430", border: "#5a6578", label: "assign" },
};

function styleFor(kind: string) {
  return KIND_STYLES[kind] ?? { bg: "#221d2c", border: "#2a2536", label: kind };
}

// Walk the tree and count total descendants under this node, so we can show
// "+N hidden" badges on collapsed nodes.
function countDescendants(n: AstTreeNode): number {
  let c = 0;
  for (const child of n.children) {
    c += 1 + countDescendants(child);
  }
  return c;
}

/**
 * Flatten the tree into React Flow nodes + edges, skipping descendants of any
 * currently-collapsed node. The `collapsed` set is by node id.
 */
function flatten(
  root: AstTreeNode,
  collapsed: Set<string>,
  selectedNodeId: string | null | undefined,
): { nodes: Node[]; edges: Edge[] } {
  const nodes: Node[] = [];
  const edges: Edge[] = [];

  function visit(n: AstTreeNode, parentId: string | null) {
    const s = styleFor(n.kind);
    const isCollapsed = collapsed.has(n.id) && n.children.length > 0;
    const hiddenCount = isCollapsed ? countDescendants(n) : 0;
    const isDrillable = DRILLDOWN_KINDS.has(n.kind) && n.end_line != null;
    const isSelected = selectedNodeId === n.id;

    // Hint text below the node — tells the user what a click will do here,
    // since the behavior depends on the kind (drill-down vs. collapse).
    let hint: string | null = null;
    let hintColor = "#6b5d85";
    if (isDrillable) {
      hint = "click to view source ↓";
      hintColor = "#c778f5";
    } else if (isCollapsed) {
      hint = `+${hiddenCount} hidden — click to expand`;
      hintColor = "#c778f5";
    } else if (n.children.length > 0) {
      hint = `${n.children.length} child${n.children.length === 1 ? "" : "ren"} — click to collapse`;
    }

    nodes.push({
      id: n.id,
      position: { x: 0, y: 0 }, // dagre fills this in
      data: {
        label: (
          <div
            style={{
              display: "flex",
              flexDirection: "column",
              alignItems: "flex-start",
              gap: 2,
              textAlign: "left",
              lineHeight: 1.25,
              width: "100%",
            }}
          >
            <div
              style={{
                fontSize: 10,
                textTransform: "uppercase",
                letterSpacing: "0.06em",
                color: s.border,
                fontWeight: 600,
              }}
            >
              {s.label}
              {n.line != null && (
                <span style={{ color: "#9a94a8", marginLeft: 6, fontWeight: 400 }}>
                  L{n.line}
                  {n.end_line != null && n.end_line !== n.line ? `–${n.end_line}` : ""}
                </span>
              )}
            </div>
            <div
              style={{
                fontSize: 12,
                fontFamily:
                  "ui-monospace, SFMono-Regular, Menlo, monospace",
                color: "#ecebf0",
                overflow: "hidden",
                textOverflow: "ellipsis",
                whiteSpace: "nowrap",
                maxWidth: 260,
              }}
              title={n.name}
            >
              {n.name}
            </div>
            {hint && (
              <div style={{ fontSize: 10, color: hintColor }}>{hint}</div>
            )}
          </div>
        ),
      },
      style: {
        background: s.bg,
        // Selected node gets a bright accent border + glow to show it's the
        // one whose source is on screen in the drill-down panel.
        border: isSelected
          ? `2px solid #c778f5`
          : `1px solid ${s.border}`,
        borderRadius: 8,
        color: "#ecebf0",
        padding: "6px 10px",
        width: 280,
        boxShadow: isSelected ? "0 0 0 2px rgba(199,120,245,0.25)" : "none",
        // Height is auto-fit via dagre using the estimate below.
      },
    });

    if (parentId != null) {
      edges.push({
        id: `${parentId}->${n.id}`,
        source: parentId,
        target: n.id,
        style: { stroke: "#3a3347", strokeWidth: 1.3 },
        markerEnd: { type: MarkerType.ArrowClosed, color: "#3a3347" },
      });
    }

    if (!isCollapsed) {
      for (const child of n.children) visit(child, n.id);
    }
  }

  visit(root, null);
  return { nodes, edges };
}

function layoutTB(nodes: Node[], edges: Edge[]): { nodes: Node[]; edges: Edge[] } {
  // Top-down layout — trees read naturally root-at-top.
  // Node height is estimated conservatively (66px) because our labels can be
  // 2–3 lines tall; dagre doesn't measure DOM and we don't want overlap.
  const nodeW = 280;
  const nodeH = 66;

  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  g.setGraph({ rankdir: "TB", nodesep: 24, ranksep: 60, marginx: 20, marginy: 20 });

  for (const n of nodes) g.setNode(n.id, { width: nodeW, height: nodeH });
  for (const e of edges) g.setEdge(e.source, e.target);

  dagre.layout(g);

  const laidOut = nodes.map((n) => {
    const pos = g.node(n.id);
    return {
      ...n,
      position: { x: pos.x - nodeW / 2, y: pos.y - nodeH / 2 },
    };
  });
  return { nodes: laidOut, edges };
}

export function AstTreeView({ tree, selectedNodeId, onSelectNode }: Props) {
  // A node id is in the set iff it is collapsed.
  const [collapsed, setCollapsed] = useState<Set<string>>(new Set());

  // Any time a new tree arrives (different file), reset collapse state so the
  // user sees the full structure first.
  useEffect(() => {
    setCollapsed(new Set());
  }, [tree.file]);

  const { rfNodes, rfEdges } = useMemo(() => {
    const { nodes, edges } = flatten(tree.root, collapsed, selectedNodeId);
    const laid = layoutTB(nodes, edges);
    return { rfNodes: laid.nodes, rfEdges: laid.edges };
  }, [tree, collapsed, selectedNodeId]);

  // Locate a node by id in the tree. Used by the click handler to decide
  // whether to drill down (fire onSelectNode) or collapse (toggle set).
  const findNode = (root: AstTreeNode, id: string): AstTreeNode | null => {
    if (root.id === id) return root;
    for (const c of root.children) {
      const hit = findNode(c, id);
      if (hit) return hit;
    }
    return null;
  };

  function handleClick(id: string) {
    const hit = findNode(tree.root, id);
    if (!hit) return;

    // Drill-down: module / class / function with a known end_line. Fire the
    // callback to the parent (App.tsx) so it fetches the source slice and
    // shows it in the side panel. We don't toggle collapse — users read the
    // body in the side panel instead of staring at the nested tree.
    if (DRILLDOWN_KINDS.has(hit.kind) && hit.end_line != null) {
      onSelectNode?.(hit);
      return;
    }

    // Otherwise: collapse/expand behavior (only if there are children).
    if (hit.children.length === 0) return;
    setCollapsed((prev) => {
      const next = new Set(prev);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  if (tree.parse_error) {
    return (
      <div className="graph-canvas" style={{ padding: 16 }}>
        <div className="error" style={{ marginBottom: 8 }}>
          Parse error: {tree.parse_error}
        </div>
        <div className="kv">
          The file failed to parse — the tree above is empty. Try a different file.
        </div>
      </div>
    );
  }

  return (
    <div className="graph-canvas">
      <div style={{ width: "100%", height: 560 }}>
        <ReactFlow
          // Remount on file switch. React Flow's ``fitView`` prop only fires
          // once on mount; without this key, picking a second file would
          // keep the first file's zoom/pan and the new tree (at different
          // dagre coordinates) would sit off-screen — looking "empty" even
          // though the nodes are there. Keyed on file path only (not on
          // collapse state) so expand/collapse preserves the user's
          // manual zoom/pan within the same file.
          key={tree.file}
          nodes={rfNodes}
          edges={rfEdges}
          onNodeClick={(_, n) => handleClick(n.id)}
          fitView
          fitViewOptions={{ padding: 0.2, minZoom: 0.3, maxZoom: 1.2 }}
          minZoom={0.15}
          maxZoom={2}
          nodesDraggable
          nodesConnectable={false}
          elementsSelectable
          proOptions={{ hideAttribution: true }}
        >
          <Background color="#2a2536" gap={18} />
          <MiniMap
            nodeColor="#9900e6"
            maskColor="rgba(15,13,19,0.7)"
            style={{ background: "#1a1720", border: "1px solid #2a2536" }}
          />
          <Controls showInteractive={false} />
        </ReactFlow>
      </div>
      {/* Color meaning — explains what each node color represents so the
          tree stays readable for first-time viewers. Grouped by role
          (structure vs. control flow vs. statements) rather than listed
          flat like the dependency graph legend. */}
      <div className="ast-color-legend">
        <div className="ast-color-legend-title">Color meaning</div>
        <div className="ast-color-legend-grid">
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#2b1a3d", borderColor: "#9900e6" }} />
            <span className="ast-legend-kind">module</span>
            <span className="ast-legend-desc">The file root — represents the whole source file.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#20324a", borderColor: "#4f9cf9" }} />
            <span className="ast-legend-kind">class</span>
            <span className="ast-legend-desc">Class, interface, enum, type alias, or struct definition.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#1e3a2a", borderColor: "#6dd38f" }} />
            <span className="ast-legend-kind">function</span>
            <span className="ast-legend-desc">Function, method, constructor, or arrow function.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#2d2a1c", borderColor: "#d4c069" }} />
            <span className="ast-legend-kind">import</span>
            <span className="ast-legend-desc">import / from / using / require / package clause.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#2a2332", borderColor: "#8a7aa8" }} />
            <span className="ast-legend-kind">control&nbsp;flow</span>
            <span className="ast-legend-desc">if / for / while / switch / with — branches the program's flow.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#332526", borderColor: "#d88080" }} />
            <span className="ast-legend-kind">try</span>
            <span className="ast-legend-desc">try / catch / except block — error-handling scope.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#1c2a2e", borderColor: "#6da9b8" }} />
            <span className="ast-legend-kind">return</span>
            <span className="ast-legend-desc">return statement — exits a function with a value.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#3a2020", borderColor: "#ff5470" }} />
            <span className="ast-legend-kind">raise</span>
            <span className="ast-legend-desc">raise / throw — signals an error up the stack.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#2a2536", borderColor: "#6b5d85" }} />
            <span className="ast-legend-kind">call</span>
            <span className="ast-legend-desc">Top-level function call inside a function body.</span>
          </div>
          <div className="ast-legend-row">
            <span className="ast-legend-swatch" style={{ background: "#202430", borderColor: "#5a6578" }} />
            <span className="ast-legend-kind">assign</span>
            <span className="ast-legend-desc">Variable / constant assignment (const, let, var, =).</span>
          </div>
        </div>
        <div className="ast-color-legend-footer">
          Click any node to open its source in the drawer.
          {tree.truncated && (
            <span style={{ color: "#ff5470", marginLeft: 10 }}>
              Tree truncated at {tree.max_nodes} nodes — showing top of file only.
            </span>
          )}
        </div>
      </div>
    </div>
  );
}
