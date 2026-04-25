/**
 * DependencyGraphView — interactive service dependency graph.
 *
 * - Nodes sized by fan-in (more dependents = bigger node = hub service)
 * - Edge thickness = import count between two services
 * - Red edges = part of a circular dependency (backend nx.simple_cycles)
 * - Click node -> fires onNodeClick(service) so the chat pre-fills a question
 *
 * Layout is computed by dagre (LR = left-to-right). We run it once whenever
 * the GraphResponse changes, not on every re-render.
 */
import { useMemo } from "react";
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

import type { GraphResponse } from "./api";

type Props = {
  graph: GraphResponse;
  onNodeClick?: (service: string) => void;
};

// Map fan-in (0..maxFanIn) to a node width/height in px.
// Heights must comfortably fit TWO lines of text (service name + "in X · out Y").
function sizeForFanIn(fanIn: number, maxFanIn: number): { w: number; h: number } {
  const minW = 160, minH = 58;
  if (maxFanIn <= 0) return { w: minW, h: minH };
  const scale = Math.sqrt(fanIn / maxFanIn); // sqrt so mid-range nodes aren't tiny
  const w = Math.round(minW + scale * 100);  // 160 -> 260
  const h = Math.round(minH + scale * 18);   // 58 -> 76
  return { w, h };
}

// Map edge weight (import count) to stroke width.
function strokeForWeight(weight: number, maxWeight: number): number {
  if (maxWeight <= 0) return 1.5;
  const t = weight / maxWeight;
  return 1.2 + t * 4.5; // 1.2px -> 5.7px
}

function layout(
  nodes: Node[],
  edges: Edge[],
  sizes: Record<string, { w: number; h: number }>,
): { nodes: Node[]; edges: Edge[] } {
  const g = new dagre.graphlib.Graph();
  g.setDefaultEdgeLabel(() => ({}));
  // LR = left-to-right: "who depends on whom" reads naturally as flow.
  // nodesep/ranksep tuned for ~10–20 node graphs; increase if you consistently
  // see node label overlap at smaller zoom levels.
  g.setGraph({ rankdir: "LR", nodesep: 55, ranksep: 120, marginx: 24, marginy: 24 });

  for (const n of nodes) {
    const s = sizes[n.id] ?? { w: 140, h: 44 };
    g.setNode(n.id, { width: s.w, height: s.h });
  }
  for (const e of edges) g.setEdge(e.source, e.target);

  dagre.layout(g);

  const laidOut = nodes.map((n) => {
    const pos = g.node(n.id);
    const s = sizes[n.id] ?? { w: 140, h: 44 };
    return {
      ...n,
      // React Flow positions are top-left; dagre gives centers.
      position: { x: pos.x - s.w / 2, y: pos.y - s.h / 2 },
      style: { ...(n.style ?? {}), width: s.w, height: s.h },
    };
  });
  return { nodes: laidOut, edges };
}

export function DependencyGraphView({ graph, onNodeClick }: Props) {
  const { rfNodes, rfEdges } = useMemo(() => {
    const maxFanIn = graph.nodes.reduce((m, n) => Math.max(m, n.fan_in), 0);
    const maxWeight = graph.edges.reduce((m, e) => Math.max(m, e.weight), 0);

    const sizes: Record<string, { w: number; h: number }> = {};
    for (const n of graph.nodes) sizes[n.service] = sizeForFanIn(n.fan_in, maxFanIn);

    const nodes: Node[] = graph.nodes.map((n) => {
      const s = sizes[n.service];
      const isHub = maxFanIn > 0 && n.fan_in >= Math.max(3, maxFanIn * 0.6);
      return {
        id: n.service,
        position: { x: 0, y: 0 }, // filled in by dagre
        data: {
          label: (
            <div
              style={{
                textAlign: "center",
                lineHeight: 1.25,
                display: "flex",
                flexDirection: "column",
                justifyContent: "center",
                gap: 4,
              }}
            >
              <div style={{ fontWeight: 600, fontSize: 13 }}>{n.service}</div>
              <div style={{ fontSize: 10, color: "#9a94a8" }}>
                in {n.fan_in} · out {n.fan_out}
              </div>
            </div>
          ),
        },
        style: {
          width: s.w,
          height: s.h,
          background: isHub ? "#2b1a3d" : "#221d2c",
          border: `1px solid ${isHub ? "#9900e6" : "#2a2536"}`,
          borderRadius: 10,
          color: "#ecebf0",
          padding: "8px 10px",
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
          cursor: onNodeClick ? "pointer" : "default",
          boxShadow: isHub ? "0 0 0 1px rgba(153,0,230,0.25)" : "none",
        },
      };
    });

    const edges: Edge[] = graph.edges.map((e) => {
      const stroke = strokeForWeight(e.weight, maxWeight);
      const color = e.is_cycle ? "#ff5470" : "#6b5d85";
      return {
        id: `${e.source}->${e.target}`,
        source: e.source,
        target: e.target,
        label: e.weight > 1 ? String(e.weight) : undefined,
        labelStyle: { fill: "#9a94a8", fontSize: 10 },
        labelBgStyle: { fill: "#1a1720", stroke: "#2a2536" },
        labelBgPadding: [3, 2],
        labelBgBorderRadius: 3,
        style: { stroke: color, strokeWidth: stroke },
        markerEnd: { type: MarkerType.ArrowClosed, color },
        animated: e.is_cycle,
      };
    });

    const laid = layout(nodes, edges, sizes);
    return { rfNodes: laid.nodes, rfEdges: laid.edges };
  }, [graph]);

  // Empty state — after hooks, before render — so the canvas doesn't look
  // broken when the indexer hasn't run yet.
  if (graph.nodes.length === 0) {
    return (
      <div className="graph-canvas" style={{ padding: 24 }}>
        <div className="kv">
          Graph is empty — click <b>Re-index repo</b> above first. The indexer
          parses the target repo and populates the service dependency map.
        </div>
      </div>
    );
  }

  return (
    <div className="graph-canvas">
      <div style={{ width: "100%", height: 580 }}>
        <ReactFlow
          nodes={rfNodes}
          edges={rfEdges}
          onNodeClick={(_, n) => onNodeClick?.(n.id)}
          fitView
          fitViewOptions={{ padding: 0.25, minZoom: 0.4, maxZoom: 1.1 }}
          minZoom={0.3}
          maxZoom={1.8}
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
      <div className="graph-legend">
        <span><span className="swatch hub" /> Hub service (high fan-in)</span>
        <span><span className="swatch edge-normal" /> Import edge (thickness = count)</span>
        <span><span className="swatch edge-cycle" /> Circular dependency</span>
      </div>
    </div>
  );
}
