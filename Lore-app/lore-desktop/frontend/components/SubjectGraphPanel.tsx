"use client";

import { useCallback, useEffect, useMemo, useRef, useState, type JSX } from "react";
import cytoscape from "cytoscape";
import clsx from "clsx";
import { AlertCircle, Loader2, Maximize2, Search } from "lucide-react";
import { api } from "@/lib/api";
import { useSplitRatio } from "@/lib/useResizable";
import type { CourseDetail, GraphNode, NodeStatus } from "@/lib/types";

// 「图谱 / 大纲」可复用面板：课程页右栏与聊天页右栏共用同一份实现。
// 自己拉取课程数据、自己持有 cytoscape 实例与分段视图，对外只暴露选中的节点 id。
//
// 滚轮缩放灵敏度：cytoscape 默认 1，也就是最灵敏。早前用的 0.2 太钝（一步几乎不动），
// 现回到最灵敏档；若后续觉得偏猛再往下调。
// （自定义该值时 cytoscape 会打印一条 console warn，属预期行为，不要去消除）

const STATUS_FILL: Record<NodeStatus, string> = {
  未开始: "#9aa5a1",
  学习中: "#3b82f6",
  已学完: "#22c55e",
};

const KIND_FILL: Record<GraphNode["kind"], string> = {
  概念: "#14b8a6",
  实操: "#3b82f6",
  实验: "#f59e0b",
};

const EDGE_GRAY = "#9aa5a1";
// 所有状态和类型均为固定亮底，标签在明暗主题中都需要深色。
const LABEL_INK = "#0b0f19";
const STAGE_COLORS = ["#dbeafe", "#dcfce7", "#fef3c7", "#fce7f3", "#ede9fe", "#cffafe"];

function getBrandColor(): string {
  if (typeof document === "undefined") return "#2563eb";
  const palette = document.documentElement.dataset.palette;
  const isDark = document.documentElement.dataset.theme === "dark";
  if (palette === "green") {
    return isDark ? "#4ade80" : "#1c5a40";
  }
  return isDark ? "#60a5fa" : "#2563eb";
}

function buildStyles(): cytoscape.StylesheetJson {
  const brandColor = getBrandColor();
  const styles: cytoscape.StylesheetJson = [
    {
      selector: "node",
      style: {
        shape: "round-rectangle",
        width: 90,
        padding: "10px",
        height: 30,
        "background-color": STATUS_FILL["未开始"],
        color: LABEL_INK,
        label: "data(label)",
        "font-size": 11,
        "text-wrap": "wrap",
        "text-overflow-wrap": "anywhere",
        "text-max-width": "90",
        "text-valign": "center",
        "text-halign": "center",
        "border-width": 1,
        "border-color": EDGE_GRAY,
      },
    },
    {
      selector: "edge",
      style: {
        width: 1.5,
        "line-color": EDGE_GRAY,
        "curve-style": "bezier",
        "target-arrow-shape": "triangle",
        "target-arrow-color": EDGE_GRAY,
        "arrow-scale": 0.9,
      },
    },
    {
      selector: "node.highlighted",
      style: {
        "border-width": 3,
        "border-color": brandColor,
        "overlay-color": brandColor,
        "overlay-opacity": 0.16,
        "overlay-padding": 6,
      },
    },
    {
      selector: "node.path-node",
      style: {
        "border-width": 2,
        "border-color": brandColor,
        "background-color": "#eff6ff",
      },
    },
    {
      selector: "node.stage-hidden, edge.stage-hidden",
      style: { display: "none" },
    },
  ];

  for (const status of Object.keys(STATUS_FILL) as NodeStatus[]) {
    styles.push({
      selector: `node[status="${status}"]`,
      style: { "background-color": STATUS_FILL[status] },
    });
  }
  STAGE_COLORS.forEach((color, index) => {
    styles.push({
      selector: `node[stageIndex="${index + 1}"]`,
      style: {"background-color": color},
    });
  });
  // Selection/path emphasis must remain visible after stage colors are applied.
  styles.push({
    selector: "node.path-node",
    style: {"background-color": pathTint(brandColor), "border-width": 2},
  });

  return styles;
}

function pathTint(color: string): string {
  // Cytoscape accepts CSS colors but not color-mix(). Keep the path tint stable
  // and readable in both themes without parsing arbitrary user input.
  return color === "#4ade80" || color === "#1c5a40" ? "#dcfce7" : "#dbeafe";
}

type CanvasSize = {width: number; height: number};
const viewports = new Map<string, CanvasSize & {zoom: number; pan: cytoscape.Position}>();

export interface SubjectGraphPanelProps {
  slug: string;
  workspace?: string | null;
  defaultView?: "graph" | "outline";
  fixedView?: "graph" | "outline";
  selectedNodeId?: string | null;
  onSelectNode?: (nodeId: string) => void;
  /** 点画布空白处取消选中（课程页用它回到"点击节点查看详情"空态；聊天右栏不需要） */
  onClearSelection?: () => void;
  /** 外部改了节点数据（如在节点详情里存了进度）时 +1，让面板重新拉一次课程数据 */
  refreshKey?: number;
  detail?: CourseDetail | null;
  /**
   * 布局（2026-10-05 拍板②）：
   * - "segmented"（默认）：图谱 / 大纲分段切换，同屏只显示其一（课程页右栏）；
   * - "stacked"：大纲在上、图谱在下同屏双栏，中间手柄拖拽调占比（聊天右栏），
   *   占比持久化到 `splitStorageKey`。
   */
  layout?: "segmented" | "stacked";
  /** stacked 布局的占比持久化键（每处双栏面板各自独立） */
  splitStorageKey?: string;
  /** className for the wrapper; the panel must fill available width/height */
}

/** 大纲列表（按学习顺序，状态着色，点击选中）：分段与双栏两种布局共用 */
function OutlineRows({
  nodes,
  selectedNodeId,
  onSelect,
}: {
  nodes: GraphNode[];
  selectedNodeId: string | null;
  onSelect: (id: string) => void;
}) {
  return (
    <>
      {nodes.map((n) => {
        const active = n.id === selectedNodeId;
        return (
          <button
            key={n.id}
            data-testid={`outline-node-${n.id}`}
            onClick={() => onSelect(n.id)}
            className={clsx(
              "flex w-full items-center gap-2 px-4 py-2 text-left text-sm transition-colors",
              active ? "bg-brand/10" : "hover:bg-[var(--muted)]",
            )}
          >
            <span
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ background: STATUS_FILL[n.status] ?? "#9aa5a1" }}
              title={n.status}
            />
            <span className={clsx("min-w-0 flex-1 truncate", active && "font-medium text-brand-dark dark:text-[var(--link)]")}>
              {n.index}. {n.title}
            </span>
            <span
              className="shrink-0 rounded px-1.5 py-0.5 text-xs"
              style={{ background: KIND_FILL[n.kind] ?? STATUS_FILL["未开始"], color: LABEL_INK }}
            >
              {n.kind}
            </span>
          </button>
        );
      })}
    </>
  );
}

export function SubjectGraphPanel({
  slug,
  workspace,
  defaultView = "graph",
  fixedView,
  selectedNodeId = null,
  onSelectNode,
  onClearSelection,
  refreshKey = 0,
  detail,
  layout = "segmented",
  splitStorageKey = "lore-subject-graph-split",
}: SubjectGraphPanelProps): JSX.Element {
  const [fetched, setCourse] = useState<CourseDetail | null>(null);
  const course = detail === undefined ? fetched : detail;
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  // 分段视图：课程页默认图谱，聊天右栏默认大纲（由 defaultView 指定）；双栏布局不使用
  const [localView, setRailView] = useState<"graph" | "outline">(defaultView);
  // 双栏布局：上栏（大纲）占比拖拽与持久化
  const split = useSplitRatio({ storageKey: splitStorageKey, defaultRatio: 50 });
  const railView = fixedView ?? localView;
  const stacked = layout === "stacked";
  const [stageFilter, setStageFilter] = useState<number | null>(null);

  // 画布容器用 state 承载（而不是 useRef）：getCourse 可能先于容器挂载返回——那一提交里
  // elements 已经非空但容器还没挂载，ref 型依赖不会触发 effect 重跑，图谱就永远建不出来。
  // state 在容器挂载时变化，effect 必然重跑。
  const [graphContainer, setGraphContainer] = useState<HTMLDivElement | null>(null);
  const cyRef = useRef<cytoscape.Core | null>(null);

  // 回调放 ref：外部的 onSelectNode 常是内联箭头（如聊天右栏 router.push），
  // 放进建图 effect 依赖会导致每次渲染都销毁重建 cytoscape。
  const onSelectRef = useRef(onSelectNode);
  useEffect(() => {
    onSelectRef.current = onSelectNode;
  }, [onSelectNode]);
  const onClearRef = useRef(onClearSelection);
  useEffect(() => {
    onClearRef.current = onClearSelection;
  }, [onClearSelection]);

  const fetchDetail = detail === undefined;
  useEffect(() => {
    if (!fetchDetail) return;
    let alive = true;
    setLoading(true);
    setError(null);
    setCourse(null);
    api
      .getCourse(slug, workspace)
      .then((detail) => {
        if (alive) setCourse(detail);
      })
      .catch((err) => {
        if (alive) {
          setCourse(null);
          setError(err instanceof Error ? err.message : String(err));
        }
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [slug, workspace, refreshKey, fetchDetail]);

  const elements = useMemo<cytoscape.ElementDefinition[]>(() => {
    if (!course) return [];
    const nodes: cytoscape.ElementDefinition[] = course.graph.nodes.map((n) => ({
      data: {
        id: n.id,
        label: n.title,
        title: n.title,
        status: n.status,
        kind: n.kind,
        stageIndex: n.stage_index ?? 1,
        index: n.index,
      },
    }));
    const edges: cytoscape.ElementDefinition[] = course.graph.edges.map((e, i) => ({
      data: { id: `e-${i}-${e.from}-${e.to}`, source: e.from, target: e.to, reason: e.reason },
    }));
    return [...nodes, ...edges];
  }, [course]);

  const topology = useRef("");
  const resizeGraph = useRef<() => void>(() => {});
  const manualViewport = useRef(false);
  useEffect(() => {
    if (!graphContainer) return;
    const cy = cytoscape({
      container: graphContainer, style: buildStyles(), layout: { name: "preset" },
    });
    cyRef.current = cy;
    topology.current = "";
    cy.on("tap", "node", event => onSelectRef.current?.(event.target.id()));
    cy.on("tap", event => { if (event.target === cy) onClearRef.current?.(); });
    let frame = 0;
    let size: CanvasSize | undefined;
    let fittedTopology = "";
    const viewportKey = JSON.stringify([workspace ?? null, slug]);
    const saved = viewports.get(viewportKey);
    manualViewport.current = !!saved;
    // fit 和动画也会触发 pan/zoom，只有手势才应退出自动适配。
    cy.on("dragpan scrollzoom pinchzoom", () => {
      cy.stop(true);
      manualViewport.current = true;
    });
    const resize = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = 0;
        const {clientWidth: width, clientHeight: height} = graphContainer;
        if (!width || !height) return;
        cy.resize();
        if (!cy.elements().length) return;
        if (size?.width === width && size.height === height && fittedTopology === topology.current) return;
        cy.stop(true);
        const previous = size ?? saved;
        if (manualViewport.current && previous) {
          // 保持原中心点对应的课程位置，即使在不同大小的面板中重新打开。
          const {zoom, pan} = !size && saved ? saved : {zoom: cy.zoom(), pan: cy.pan()};
          cy.viewport({zoom, pan: {
            x: pan.x + (width - previous.width) / 2,
            y: pan.y + (height - previous.height) / 2,
          }});
        } else {
          cy.fit(undefined, 24);
        }
        size = {width, height};
        fittedTopology = topology.current;
      });
    };
    resizeGraph.current = resize;
    const observer = new ResizeObserver(resize);
    observer.observe(graphContainer);
    return () => {
      observer.disconnect();
      cancelAnimationFrame(frame);
      resizeGraph.current = () => {};
      if (size) {
        viewports.delete(viewportKey);
        if (manualViewport.current) viewports.set(viewportKey, {...size, zoom: cy.zoom(), pan: cy.pan()});
        const oldest = viewports.keys().next().value;
        if (viewports.size > 40 && oldest) viewports.delete(oldest);
      }
      cy.destroy();
      cyRef.current = null;
    };
  }, [graphContainer, slug, workspace]);

  useEffect(() => {
    const cy = cyRef.current;
    if (!cy) return;
    const nextTopology = JSON.stringify(elements.map(({data}) => [data.id, data.source, data.target, data.label]));
    if (topology.current !== nextTopology) {
      topology.current = nextTopology;
      cy.json({elements});
      if (elements.length) {
        // Size each node from the actual wrapped label before laying out its edges.
        cy.nodes().forEach(node => {
          const label = node.boundingBox({includeNodes: false, includeEdges: false, includeOverlays: false});
          node.style({width: Math.max(40, label.w), height: Math.max(30, label.h)});
        });
        cy.layout({name: "breadthfirst", directed: true, fit: false, padding: 24, spacingFactor: 1.15}).run();
      }
    } else {
      cy.batch(() => elements.forEach(({data}) => { if (data.id) cy.getElementById(data.id).data(data); }));
    }
    cy.batch(() => {
      cy.nodes().removeClass("highlighted");
      cy.nodes().removeClass("path-node");
      cy.nodes().removeClass("stage-hidden");
      cy.edges().removeClass("stage-hidden");
      if (stageFilter != null) {
        cy.nodes().filter(node => node.data("stageIndex") !== stageFilter).addClass("stage-hidden");
        cy.edges().filter(edge => edge.source().hasClass("stage-hidden") || edge.target().hasClass("stage-hidden"))
          .addClass("stage-hidden");
      }
      if (selectedNodeId) {
        const selected = cy.getElementById(selectedNodeId);
        selected.addClass("highlighted");
        selected.predecessors("node").addClass("path-node");
      }
    });
    if (stageFilter != null && !manualViewport.current) {
      const visible = cy.elements().not(".stage-hidden");
      if (visible.nonempty()) cy.fit(visible, 24);
    }
    resizeGraph.current();
  }, [elements, graphContainer, railView, selectedNodeId, slug, workspace, stageFilter]);

  const selectNode = useCallback((id: string) => {
    onSelectRef.current?.(id);
  }, []);

  // 重置视口：带 200ms 动画拟合全部节点（cy.fit 本身不支持动画参数，走 cy.animate 的 fit 选项）
  const resetViewport = useCallback(() => {
    const cy = cyRef.current;
    if (!cy) return;
    manualViewport.current = false;
    cy.stop(true);
    if (matchMedia("(prefers-reduced-motion: reduce)").matches) {
      cy.fit(cy.elements().not(".stage-hidden"), 24);
      return;
    }
    cy.animate({ fit: { eles: cy.elements().not(".stage-hidden"), padding: 24 } }, { duration: 200 });
  }, []);

  const nodes = course?.graph.nodes ?? [];
  const [query, setQuery] = useState("");
  useEffect(() => {
    setStageFilter(null);
    setQuery("");
  }, [slug, workspace]);
  const matching = useMemo(() => {
    const value = query.trim().toLocaleLowerCase();
    return value ? nodes.filter(node => `${node.title} ${node.concepts.join(" ")}`.toLocaleLowerCase().includes(value)) : [];
  }, [nodes, query]);
  const stageOptions = useMemo(
    () => [...new Set(nodes.map(node => node.stage_index ?? 1))].sort((a, b) => a - b),
    [nodes],
  );

  return (
    <div className="flex h-full w-full min-w-0 flex-col">
      {/* 分段切换：图谱 / 大纲（仅分段布局；双栏布局两视图同屏，无需切换） */}
      {!stacked && !fixedView && (
        <div
          role="group"
          aria-label="课程右栏视图切换"
          className="inline-flex shrink-0 gap-1 border-b px-3 py-2"
          style={{ borderColor: "var(--border)" }}
        >
          <button
            data-testid="rail-view-graph"
            onClick={() => setRailView("graph")}
            aria-pressed={railView === "graph"}
            className={clsx(
              "rounded-md px-3 py-1 text-xs transition-colors",
              railView === "graph"
                ? "bg-brand/10 font-medium text-brand-dark dark:text-[var(--link)]"
                : "opacity-70 hover:bg-[var(--muted)] hover:opacity-100",
            )}
          >
            图谱
          </button>
          <button
            data-testid="rail-view-outline"
            onClick={() => setRailView("outline")}
            aria-pressed={railView === "outline"}
            className={clsx(
              "rounded-md px-3 py-1 text-xs transition-colors",
              railView === "outline"
                ? "bg-brand/10 font-medium text-brand-dark dark:text-[var(--link)]"
                : "opacity-70 hover:bg-[var(--muted)] hover:opacity-100",
            )}
          >
            大纲
          </button>
        </div>
      )}
      {course && !stacked && railView === "graph" && (
        <div className="flex shrink-0 items-center gap-2 border-b px-3 py-2 text-xs" style={{borderColor: "var(--border)"}}>
          <Search size={14} aria-hidden="true" className="text-secondary"/>
          <input aria-label="搜索图谱节点" value={query} onChange={event => setQuery(event.target.value)}
            placeholder="搜索课时或能力" className="min-w-0 flex-1 bg-transparent outline-none"/>
          {matching[0] && <button type="button" className="text-[var(--link)] hover:underline"
            onClick={() => {
              const match = matching[0];
              const stage = match.stage_index ?? 1;
              if (stageFilter != null && stageFilter !== stage) setStageFilter(stage);
              selectNode(match.id);
            }}>定位</button>}
        </div>
      )}
      {course && !stacked && railView === "graph" && stageOptions.length > 1 && (
        <div className="flex shrink-0 items-center gap-2 border-b px-3 py-2 text-xs" style={{borderColor: "var(--border)"}}>
          <label htmlFor="graph-stage-filter">学习阶段</label>
          <select id="graph-stage-filter" value={stageFilter ?? ""} onChange={event => {
            const value = event.target.value;
            setStageFilter(value ? Number(value) : null);
          }} className="rounded border bg-transparent px-2 py-1">
            <option value="">全部阶段</option>
            {stageOptions.map(stage => <option key={stage} value={stage}>阶段 {stage}</option>)}
          </select>
          {selectedNodeId && <button type="button" className="ml-auto text-[var(--link)] hover:underline" onClick={() => {
            const cy = cyRef.current;
            if (!cy) return;
            const selected = cy.getElementById(selectedNodeId);
            if (selected.nonempty()) {
              manualViewport.current = false;
              const path = selected.union(selected.predecessors("node"));
              cy.animate({fit: {eles: path, padding: 32}}, {duration: 200});
            }
          }}>聚焦当前路径</button>}
        </div>
      )}

      {/* 分段内容：两个视图都常驻挂载，用 hidden（display:none）切换，避免画布销毁重建 */}
      <div className="relative min-h-0 flex-1 overflow-hidden">
        {stacked ? (
          /* 双栏（2026-10-05 拍板②）：大纲在上、图谱在下，中间手柄拖拽调占比。
             画布尺寸随手柄拖动变化，靠已有的 ResizeObserver 触发 cy.resize()+fit。 */
          <div ref={split.containerRef} className="flex h-full min-h-0 flex-col">
            <div
              data-testid="course-outline"
              className="min-h-0 overflow-y-auto py-1.5"
              style={{ flexBasis: `${split.ratio}%`, flexGrow: 0, flexShrink: 0 }}
            >
              <OutlineRows nodes={nodes} selectedNodeId={selectedNodeId} onSelect={selectNode} />
            </div>
            <div
              role="separator"
              aria-orientation="horizontal"
              aria-label="调整大纲与图谱占比"
              title="拖动调整大纲与图谱占比"
              onMouseDown={split.startResize}
              className={clsx(
                "relative z-10 h-1.5 shrink-0 cursor-row-resize transition-colors",
                split.resizing ? "bg-brand/30" : "bg-transparent hover:bg-brand/20",
              )}
            />
            <div className="relative min-h-0 flex-1 bg-dot-matrix bg-[var(--surface-canvas)]">
              <div ref={setGraphContainer} data-testid="course-graph-canvas" className="h-full w-full" />
              <button
            type="button"
                onClick={resetViewport}
                className="absolute bottom-3 right-3 z-10 flex h-8 w-8 items-center justify-center rounded-lg border bg-surface-card text-secondary transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                style={{ borderColor: "var(--border)" }}
                title="重置视口"
            aria-label="重置图谱视口"
              >
                <Maximize2 className="h-4 w-4" />
              </button>
              <div className="sr-only" role="group" aria-label="节点列表">
                {nodes.map((n) => (
                  <button
                    type="button"
                    key={n.id}
                    data-testid={`graph-node-${n.id}`}
                    aria-label={`图谱节点 ${n.index}`}
                    onClick={() => selectNode(n.id)}
                  >
                    {n.index}. {n.title}
                  </button>
                ))}
              </div>
              <div className="pointer-events-none absolute left-3 top-3 rounded-lg border bg-[var(--surface-card)]/90 p-2 text-[10px] shadow-sm">
                <p className="mb-1 font-medium">学习阶段</p>
                <div className="flex flex-wrap gap-x-2 gap-y-1">
                  {(course?.coherence?.milestones ?? []).slice(0, 6).map(stage => (
                    <span key={stage.id} className="inline-flex items-center gap-1">
                      <i className="h-2 w-2 rounded-full" style={{background: STAGE_COLORS[(stage.index - 1) % STAGE_COLORS.length]}}/>
                      阶段 {stage.index}
                    </span>
                  ))}
                </div>
              </div>
            </div>
          </div>
        ) : (
          <>
            {/* 图谱视图：画布 + 右下角重置视口按钮 + sr-only 节点按钮 */}
            <div
              className={clsx(
                "relative h-full w-full bg-dot-matrix bg-[var(--surface-canvas)]",
                railView !== "graph" && "hidden",
              )}
            >
              <div
                ref={setGraphContainer}
                data-testid="course-graph-canvas"
                className="h-full w-full"
              />
              <button
                type="button"
                onClick={resetViewport}
                className="absolute bottom-3 right-3 z-10 flex h-8 w-8 items-center justify-center rounded-lg border bg-surface-card text-secondary transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                style={{ borderColor: "var(--border)" }}
                title="重置视口"
                aria-label="重置图谱视口"
              >
                <Maximize2 className="h-4 w-4" />
              </button>
              <div className="sr-only" role="group" aria-label="节点列表">
                {nodes.map((n) => (
                  <button
                    type="button"
                    key={n.id}
                    data-testid={`graph-node-${n.id}`}
                    aria-label={`图谱节点 ${n.index}`}
                    onClick={() => selectNode(n.id)}
                  >
                    {n.index}. {n.title}
                  </button>
                ))}
              </div>
            </div>

            {/* 大纲视图：按学习顺序，状态着色，点击选中节点 */}
            <div
              data-testid="course-outline"
              className={clsx("h-full overflow-y-auto py-1.5", railView !== "outline" && "hidden")}
            >
              <OutlineRows nodes={nodes} selectedNodeId={selectedNodeId} onSelect={selectNode} />
            </div>
          </>
        )}

        {/* 加载 / 错误浮层：保持画布与大纲常驻挂载 */}
        {loading && (
          <div role="status" className="absolute inset-0 flex items-center justify-center bg-surface-canvas text-muted">
            <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
            <span className="sr-only">正在加载课程路线…</span>
          </div>
        )}
        {!loading && error && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-2 px-4 text-center">
            <AlertCircle className="h-5 w-5 text-danger" aria-hidden="true" />
            <p role="alert" className="max-w-full break-words text-xs text-danger">{error}</p>
          </div>
        )}
      </div>
    </div>
  );
}
