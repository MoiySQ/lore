"use client";

import { graphlib, layout, type Point } from "@dagrejs/dagre";
import { Check, Circle, GitBranch, List, Play } from "lucide-react";
import { useId, useMemo } from "react";

const icons = {start: Play, step: Circle, decision: GitBranch, end: Check};
type Kind = keyof typeof icons;
type Node = {id: string; kind: Kind; title: string; detail?: string};
type Edge = {from: string; to: string; label?: string};

function parseFlow(source: string) {
  const [title, ...lines] = source.split(/\r?\n/).map(line => line.trim()).filter(Boolean);
  if (!title || lines.length < 2 || lines.length > 20) return null;
  const nodes: Node[] = [];
  const edges: Edge[] = [];
  const id = "[a-z][a-z0-9_-]{0,23}";
  const nodePattern = new RegExp(`^(${id})\\s*\\|\\s*(start|step|decision|end)\\s*\\|\\s*([^|]+)(?:\\|\\s*([^|]+))?$`);
  const edgePattern = new RegExp(`^(${id})\\s*->\\s*(${id})(?:\\s*\\|\\s*([^|]+))?$`);
  if (lines.every(line => !line.includes("|") && !line.includes("->"))) {
    for (const [index, label] of lines.entries()) {
      nodes.push({id: String(index), title: label, kind: index === 0 ? "start" : index === lines.length - 1 ? "end" : "step"});
      if (index) edges.push({from: String(index - 1), to: String(index)});
    }
  } else {
    for (const line of lines) {
      const node = nodePattern.exec(line);
      const edge = edgePattern.exec(line);
      if (node?.[3].trim()) nodes.push({id: node[1], kind: node[2] as Kind, title: node[3].trim(), detail: node[4]?.trim()});
      else if (edge) edges.push({from: edge[1], to: edge[2], label: edge[3]?.trim()});
      else return null;
    }
  }
  const byId = new Map(nodes.map(node => [node.id, node]));
  if (nodes.length < 2 || nodes.length > 8 || byId.size !== nodes.length || !edges.length || edges.length > 12 ||
      nodes.some(node => node.title.length > 48 || (node.detail?.length ?? 0) > 64) ||
      edges.some(edge => !byId.has(edge.from) || !byId.has(edge.to) || (edge.label?.length ?? 0) > 24) ||
      new Set(edges.map(edge => `${edge.from}:${edge.to}`)).size !== edges.length) return null;
  return {title, nodes, edges, byId};
}

function placeFlow(flow: NonNullable<ReturnType<typeof parseFlow>>) {
  const graph = new graphlib.Graph().setGraph({rankdir: "TB", ranksep: 38, nodesep: 18, marginx: 12, marginy: 12});
  for (const node of flow.nodes) {
    const height = 50 + Math.max(0, Math.ceil(node.title.length / 11) - 1) * 20 +
      (node.detail ? 9 + Math.ceil(node.detail.length / 13) * 18 : 0);
    graph.setNode(node.id, {width: 194, height});
  }
  for (const edge of flow.edges) {
    graph.setEdge(edge.from, edge.to, {width: edge.label ? edge.label.length * 13 + 18 : 0, height: edge.label ? 24 : 0});
  }
  layout(graph);
  return graph;
}

export function LessonFlow({source}: {source: string}) {
  const id = useId();
  const flow = useMemo(() => parseFlow(source), [source]);
  const graph = useMemo(() => flow && placeFlow(flow), [flow]);
  const dimensions = graph?.graph();
  if (!flow || !graph || !Number.isFinite(dimensions?.width) || !Number.isFinite(dimensions?.height)) return <details className="lesson-flow">
    <summary>流程图暂时无法绘制，查看原文</summary>
    <pre className="mt-3 whitespace-pre-wrap wrap-anywhere text-sm">{source}</pre>
  </details>;

  const {width, height} = dimensions;
  return <figure className="lesson-flow">
    <figcaption id={id} className="lesson-flow-title">{flow.title}</figcaption>
    <div className="lesson-flow-viewport" role="region" aria-labelledby={id} tabIndex={0}>
      <div className="lesson-flow-canvas" style={{width, height}} aria-hidden="true">
        <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} className="absolute inset-0">
          <defs><marker id={`${id}-arrow`} viewBox="0 0 10 10" refX="9" refY="5"
            markerWidth="6" markerHeight="6" orient="auto">
            <path d="M 0 0 L 10 5 L 0 10 Z" fill="currentColor"/>
          </marker></defs>
          {flow.edges.map(edge => {
            const {points}: {points: Point[]} = graph.edge(edge.from, edge.to);
            return <polyline key={`${edge.from}:${edge.to}`} points={points.map(({x, y}) => `${x},${y}`).join(" ")}
              fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinejoin="round" markerEnd={`url(#${id}-arrow)`}/>;
          })}
        </svg>
        {flow.edges.map(edge => {
          if (!edge.label) return null;
          const {x, y} = graph.edge(edge.from, edge.to);
          return <span className="lesson-flow-edge" key={`${edge.from}:${edge.to}`} style={{left: x, top: y}}>{edge.label}</span>;
        })}
        {flow.nodes.map(node => {
          const {x, y, width, height} = graph.node(node.id);
          const Icon = icons[node.kind];
          return <div className="lesson-flow-node" data-kind={node.kind} key={node.id}
            style={{left: x - width / 2, top: y - height / 2, width, height}}>
            <span className="lesson-flow-icon"><Icon size={14}/></span>
            <span className="min-w-0">
              <strong>{node.title}</strong>
              {node.detail && <small>{node.detail}</small>}
            </span>
          </div>;
        })}
      </div>
    </div>
    <details className="lesson-flow-transcript">
      <summary><List size={15} aria-hidden="true"/>查看文字流程</summary>
      <ul>
        {flow.nodes.map(node => <li key={node.id}>
          <strong>{node.title}</strong>{node.detail && ` · ${node.detail}`}
          {flow.edges.filter(edge => edge.from === node.id).map(edge => <span key={edge.to}>
            {edge.label ? `${edge.label} → ` : "→ "}{flow.byId.get(edge.to)?.title}
          </span>)}
        </li>)}
      </ul>
    </details>
  </figure>;
}
