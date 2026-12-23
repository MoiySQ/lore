"use client";

import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type JSX,
  type PointerEvent as ReactPointerEvent,
} from "react";
import clsx from "clsx";
import {
  AlertCircle,
  ChevronDown,
  ChevronRight,
  Loader2,
  Maximize2,
  Minus,
  Plus,
  Search,
} from "lucide-react";
import { api } from "@/lib/api";
import { useSplitRatio } from "@/lib/useResizable";
import type { CourseDetail, GraphNode, NodeStatus } from "@/lib/types";

// 课程思维导图：中心为课程主题，第一层为学习阶段，第二层为课时。
// 不再使用 Canvas/图布局库，节点是真实的 HTML 按钮：长标题自然换行、可读可点、
// 可拖拽平移与滚轮/按钮缩放，布局坐标完全由数据推导，尺寸变化时稳定可复现。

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

const STAGE_COLORS = ["#dbeafe", "#dcfce7", "#fef3c7", "#fce7f3", "#ede9fe", "#cffafe"];

const ROOT_W = 224;
const ROOT_H = 92;
const STAGE_W = 216;
const STAGE_H = 88;
const LESSON_W = 284;
const LESSON_H = 96;
const ROW_STEP = 108;
const COL_STEP = LESSON_W + 20;
const STAGE_GAP = 28;
const ROOT_GAP = 112;
const STAGE_GAP_X = 88;
const MIN_ZOOM = 0.35;
const MAX_ZOOM = 1.6;

export interface SubjectGraphPanelProps {
  slug: string;
  workspace?: string | null;
  defaultView?: "graph" | "outline";
  fixedView?: "graph" | "outline";
  selectedNodeId?: string | null;
  onSelectNode?: (nodeId: string) => void;
  onClearSelection?: () => void;
  refreshKey?: number;
  detail?: CourseDetail | null;
  layout?: "segmented" | "stacked";
  splitStorageKey?: string;
}

type StageSource = {
  id: string;
  index: number;
  deliverable: string;
  nodes: GraphNode[];
};

type LessonPosition = {
  node: GraphNode;
  x: number;
  y: number;
  w: number;
  h: number;
};

type StagePosition = {
  id: string;
  index: number;
  deliverable: string;
  x: number;
  y: number;
  w: number;
  h: number;
  collapsed: boolean;
  lessons: LessonPosition[];
};

type MindLayout = {
  root: { x: number; y: number; w: number; h: number };
  stages: StagePosition[];
  lessons: Map<string, LessonPosition>;
  lessonStage: Map<string, string>;
  bbox: { minX: number; minY: number; maxX: number; maxY: number };
};

function buildStageSources(course: CourseDetail): StageSource[] {
  const nodes = [...course.graph.nodes].sort((a, b) => a.index - b.index);
  const byId = new Map(nodes.map((node) => [node.id, node]));
  const seen = new Set<string>();
  const stages: StageSource[] = [];

  const milestones = [...(course.coherence?.milestones ?? [])].sort((a, b) => a.index - b.index);
  for (const milestone of milestones) {
    const stageNodes = (milestone.lesson_ids ?? [])
      .map((id) => byId.get(id))
      .filter((node): node is GraphNode => Boolean(node));
    for (const node of stageNodes) seen.add(node.id);
    stages.push({
      id: milestone.id || `stage-${milestone.index}`,
      index: milestone.index,
      deliverable: milestone.deliverable || "",
      nodes: stageNodes,
    });
  }

  const leftovers = new Map<number, GraphNode[]>();
  for (const node of nodes) {
    if (seen.has(node.id)) continue;
    const index = node.stage_index ?? 1;
    const bucket = leftovers.get(index) ?? [];
    bucket.push(node);
    leftovers.set(index, bucket);
  }
  for (const [index, stageNodes] of [...leftovers.entries()].sort((a, b) => a[0] - b[0])) {
    const existing = stages.find((stage) => stage.index === index);
    if (existing) {
      existing.nodes = [...existing.nodes, ...stageNodes].sort((a, b) => a.index - b.index);
      for (const node of stageNodes) seen.add(node.id);
    } else {
      stages.push({
        id: `stage-${index}`,
        index,
        deliverable: "",
        nodes: stageNodes.sort((a, b) => a.index - b.index),
      });
    }
  }
  // 阶段里可能有里程碑声明了但当前未发布的课时，按编号顺序保持稳定。
  for (const stage of stages) stage.nodes.sort((a, b) => a.index - b.index);
  return stages.sort((a, b) => a.index - b.index);
}

function buildLayout(visible: StageSource[], collapsed: Record<string, boolean>): MindLayout | null {
  if (!visible.length) return null;
  const lessonCount = visible.reduce((sum, stage) => sum + stage.nodes.length, 0);
  const twoColumns = lessonCount > 12;
  const rootX = ROOT_W / 2;
  const stageLeft = ROOT_W + ROOT_GAP;
  const stageCenterX = stageLeft + STAGE_W / 2;
  const lessonLeft = stageLeft + STAGE_W + STAGE_GAP_X;
  const lessons = new Map<string, LessonPosition>();
  const lessonStage = new Map<string, string>();
  const stagePositions: Array<Omit<StagePosition, "x" | "y" | "lessons"> & { top: number; lessons: LessonPosition[] }> = [];

  let cursorY = 0;
  for (const stage of visible) {
    const isCollapsed = Boolean(collapsed[stage.id]);
    const stageLessons = isCollapsed ? [] : stage.nodes;
    const columns = twoColumns && stageLessons.length > 1 ? 2 : 1;
    const rows = Math.max(1, Math.ceil(stageLessons.length / columns));
    const blockHeight = Math.max(STAGE_H, rows * ROW_STEP - (ROW_STEP - LESSON_H));
    const top = cursorY;
    const positioned: LessonPosition[] = stageLessons.map((node, i) => {
      const column = i % columns;
      const row = Math.floor(i / columns);
      const item: LessonPosition = {
        node,
        x: lessonLeft + column * COL_STEP + LESSON_W / 2,
        y: top + row * ROW_STEP + LESSON_H / 2,
        w: LESSON_W,
        h: LESSON_H,
      };
      lessons.set(node.id, item);
      lessonStage.set(node.id, stage.id);
      return item;
    });
    stagePositions.push({
      id: stage.id,
      index: stage.index,
      deliverable: stage.deliverable,
      w: STAGE_W,
      h: STAGE_H,
      collapsed: isCollapsed,
      top,
      lessons: positioned,
    });
    cursorY = top + blockHeight + STAGE_GAP;
  }

  const stages: StagePosition[] = stagePositions.map((stage) => {
    const centerY = stage.top + Math.max(STAGE_H, (() => {
      const columns = twoColumns && stage.lessons.length > 1 ? 2 : 1;
      const rows = Math.max(1, Math.ceil(stage.lessons.length / columns));
      return rows * ROW_STEP - (ROW_STEP - LESSON_H);
    })()) / 2;
    return { ...stage, x: stageCenterX, y: centerY };
  });

  const firstCenter = stages[0].y;
  const lastCenter = stages[stages.length - 1].y;
  const rootY = (firstCenter + lastCenter) / 2;

  let maxX = stageLeft + STAGE_W;
  for (const lesson of lessons.values()) maxX = Math.max(maxX, lesson.x + lesson.w / 2);
  const maxY = Math.max(...stages.map((stage) => stage.y + STAGE_H / 2));
  const minY = Math.min(...stages.map((stage) => stage.y - STAGE_H / 2));

  return {
    root: { x: rootX, y: rootY, w: ROOT_W, h: ROOT_H },
    stages,
    lessons,
    lessonStage,
    bbox: { minX: 0, minY, maxX, maxY },
  };
}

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
      {nodes.map((node) => {
        const active = node.id === selectedNodeId;
        return (
          <button
            key={node.id}
            type="button"
            data-testid={`outline-node-${node.id}`}
            onClick={() => onSelect(node.id)}
            className={clsx(
              "flex w-full items-center gap-2 px-4 py-2 text-left text-sm transition-colors",
              active ? "bg-brand/10" : "hover:bg-[var(--muted)]",
            )}
          >
            <span
              className="h-2 w-2 shrink-0 rounded-full"
              style={{ background: STATUS_FILL[node.status] ?? STATUS_FILL["未开始"] }}
              title={node.status}
            />
            <span className={clsx("min-w-0 flex-1 break-words", active && "font-medium text-brand-dark dark:text-[var(--link)]")}>
              {node.index}. {node.title}
            </span>
            <span
              className="shrink-0 rounded px-1.5 py-0.5 text-xs"
              style={{ background: KIND_FILL[node.kind] ?? STATUS_FILL["未开始"], color: "#0b0f19" }}
            >
              {node.kind}
            </span>
          </button>
        );
      })}
    </>
  );
}

function clampZoom(value: number): number {
  return Math.max(MIN_ZOOM, Math.min(MAX_ZOOM, value));
}

export function CourseMindMap({
  slug,
  workspace,
  defaultView = "outline",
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
  const [localView, setRailView] = useState<"graph" | "outline">(defaultView);
  const [stageFilter, setStageFilter] = useState<number | null>(null);
  const [query, setQuery] = useState("");
  const [collapsed, setCollapsed] = useState<Record<string, boolean>>({});
  const [zoom, setZoom] = useState(1);
  const [pan, setPan] = useState({ x: 0, y: 0 });
  // 用户手动缩放/平移后，窗口尺寸变化不再强制重置视口；点击“重置图谱视口”恢复自动适配。
  const manualRef = useRef(false);
  const [size, setSize] = useState({ width: 0, height: 0 });
  const surfaceRef = useRef<HTMLDivElement | null>(null);
  const split = useSplitRatio({ storageKey: splitStorageKey, defaultRatio: 50 });
  const railView = fixedView ?? localView;
  const stacked = layout === "stacked";

  const fetchDetail = detail === undefined;
  useEffect(() => {
    if (!fetchDetail) return;
    let alive = true;
    setLoading(true);
    setError(null);
    api
      .getCourse(slug, workspace)
      .then((loaded) => {
        if (alive) setCourse(loaded);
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

  const nodes = useMemo(
    () => (course ? [...course.graph.nodes].sort((a, b) => a.index - b.index) : []),
    [course],
  );
  const stages = useMemo(() => (course ? buildStageSources(course) : []), [course]);
  const stageOptions = useMemo(
    () => [...new Set(stages.map((stage) => stage.index))].sort((a, b) => a - b),
    [stages],
  );
  const visibleStages = useMemo(
    () => stages.filter((stage) => stageFilter == null || stage.index === stageFilter),
    [stages, stageFilter],
  );
  const effectiveCollapsed = useMemo(() => {
    if (stageFilter == null) return collapsed;
    const next = { ...collapsed };
    for (const stage of visibleStages) next[stage.id] = false;
    return next;
  }, [collapsed, stageFilter, visibleStages]);
  const visibleLayout = useMemo(
    () => buildLayout(visibleStages, effectiveCollapsed),
    [visibleStages, effectiveCollapsed],
  );
  const matching = useMemo(() => {
    const value = query.trim().toLocaleLowerCase();
    if (!value) return [];
    return nodes.filter((node) =>
      `${node.index} ${node.title} ${node.kind} ${node.concepts.join(" ")} ${node.objective}`
        .toLocaleLowerCase()
        .includes(value),
    );
  }, [nodes, query]);

  const measuredRef = useRef({ width: 0, height: 0 });
  useLayoutEffect(() => {
    const element = surfaceRef.current;
    if (!element) return;
    const measure = () => {
      const width = element.clientWidth;
      const height = element.clientHeight;
      if (width === measuredRef.current.width && height === measuredRef.current.height) return;
      measuredRef.current = { width, height };
      setSize({ width, height });
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [course !== null, stacked, railView]);

  const layoutSignature = useMemo(
    () => visibleLayout
      ? JSON.stringify({
          root: [visibleLayout.root.x, visibleLayout.root.y],
          stages: visibleLayout.stages.map((stage) => [
            stage.id,
            stage.collapsed,
            stage.lessons.map((lesson) => [lesson.node.id, lesson.x, lesson.y]),
          ]),
        })
      : "",
    [visibleLayout],
  );
  const lastLayoutRef = useRef("");

  const fitView = useCallback(() => {
    if (!visibleLayout || size.width <= 0 || size.height <= 0) return;
    manualRef.current = false;
    const { minX, minY, maxX, maxY } = visibleLayout.bbox;
    const width = Math.max(1, maxX - minX);
    const height = Math.max(1, maxY - minY);
    const padding = 28;
    const nextZoom = clampZoom(Math.min(1.1, (size.width - padding * 2) / width, (size.height - padding * 2) / height));
    setZoom(nextZoom);
    setPan({
      x: (size.width - width * nextZoom) / 2 - minX * nextZoom,
      y: (size.height - height * nextZoom) / 2 - minY * nextZoom,
    });
  }, [visibleLayout, size.width, size.height]);

  useEffect(() => {
    const layoutChanged = lastLayoutRef.current !== layoutSignature;
    lastLayoutRef.current = layoutSignature;
    if (layoutChanged || !manualRef.current) fitView();
  }, [fitView, layoutSignature]);

  const zoomRef = useRef({ zoom, pan });
  zoomRef.current = { zoom, pan };
  useEffect(() => {
    const element = surfaceRef.current;
    if (!element) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = element.getBoundingClientRect();
      const current = zoomRef.current;
      manualRef.current = true;
      const nextZoom = clampZoom(current.zoom * (event.deltaY < 0 ? 1.1 : 1 / 1.1));
      const pointerX = event.clientX - rect.left;
      const pointerY = event.clientY - rect.top;
      const worldX = (pointerX - current.pan.x) / current.zoom;
      const worldY = (pointerY - current.pan.y) / current.zoom;
      setZoom(nextZoom);
      setPan({
        x: pointerX - worldX * nextZoom,
        y: pointerY - worldY * nextZoom,
      });
    };
    element.addEventListener("wheel", onWheel, { passive: false });
    return () => element.removeEventListener("wheel", onWheel);
  }, [course !== null, stacked, railView]);

  const pendingFocusRef = useRef<string | null>(null);
  const zoomAroundCenter = useCallback((factor: number) => {
    manualRef.current = true;
    setZoom((currentZoom) => {
      const nextZoom = clampZoom(currentZoom * factor);
      setPan((currentPan) => ({
        x: size.width / 2 - ((size.width / 2 - currentPan.x) / currentZoom) * nextZoom,
        y: size.height / 2 - ((size.height / 2 - currentPan.y) / currentZoom) * nextZoom,
      }));
      return nextZoom;
    });
  }, [size.width, size.height]);

  const focusLesson = useCallback(
    (nodeId: string) => {
      if (!visibleLayout || size.width <= 0 || size.height <= 0) return false;
      const target = visibleLayout.lessons.get(nodeId);
      if (!target) return false;
      manualRef.current = true;
      const nextZoom = clampZoom(Math.max(zoomRef.current.zoom, 0.92));
      setZoom(nextZoom);
      setPan({
        x: size.width / 2 - target.x * nextZoom,
        y: size.height / 2 - target.y * nextZoom,
      });
      return true;
    },
    [visibleLayout, size.width, size.height],
  );

  const selectNode = useCallback(
    (nodeId: string) => {
      pendingFocusRef.current = nodeId;
      onSelectNode?.(nodeId);
      if (nodeId === selectedNodeId) focusLesson(nodeId);
    },
    [focusLesson, onSelectNode, selectedNodeId],
  );

  // 外部或内部选中变化：如果节点所在阶段被折叠/筛掉，先恢复，再居中显示该节点。
  useEffect(() => {
    if (!selectedNodeId) return;
    const node = nodes.find((item) => item.id === selectedNodeId);
    if (!node) return;
    const stage = stages.find((item) => item.nodes.some((lesson) => lesson.id === selectedNodeId));
    if (!stage) return;
    setCollapsed((current) => (current[stage.id] ? { ...current, [stage.id]: false } : current));
    setStageFilter((current) => (current != null && current !== stage.index ? null : current));
    pendingFocusRef.current = selectedNodeId;
  }, [selectedNodeId, nodes, stages]);

  useEffect(() => {
    if (!selectedNodeId || !visibleLayout || pendingFocusRef.current !== selectedNodeId) return;
    if (size.width <= 0 || size.height <= 0) return;
    if (visibleLayout.lessons.has(selectedNodeId)) {
      pendingFocusRef.current = null;
      focusLesson(selectedNodeId);
    }
  }, [selectedNodeId, visibleLayout, size.width, size.height, focusLesson]);

  const dragRef = useRef<{ pointerId: number; startX: number; startY: number; panX: number; panY: number; moved: boolean } | null>(null);
  const onPointerDown = (event: ReactPointerEvent<HTMLDivElement>) => {
    if (event.button !== 0) return;
    const target = event.target as HTMLElement;
    if (target.closest("[data-mindmap-node='true']")) return;
    // 工具栏按钮在画布内部：不能让画布捕获指针，否则 click 会被重定向，按钮失效。
    if (target.closest("button, a, input, select, textarea, [role='button']")) return;
    const element = surfaceRef.current;
    if (!element) return;
    dragRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      panX: pan.x,
      panY: pan.y,
      moved: false,
    };
    element.setPointerCapture?.(event.pointerId);
  };
  const onPointerMove = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    const dx = event.clientX - drag.startX;
    const dy = event.clientY - drag.startY;
    if (Math.abs(dx) > 3 || Math.abs(dy) > 3) {
      drag.moved = true;
      manualRef.current = true;
    }
    setPan({ x: drag.panX + dx, y: drag.panY + dy });
  };
  const finishDrag = (event: ReactPointerEvent<HTMLDivElement>) => {
    const drag = dragRef.current;
    if (!drag || drag.pointerId !== event.pointerId) return;
    dragRef.current = null;
    surfaceRef.current?.releasePointerCapture?.(event.pointerId);
    if (!drag.moved && event.target === surfaceRef.current) onClearSelection?.();
  };

  const selectedStageId = selectedNodeId ? visibleLayout?.lessonStage.get(selectedNodeId) ?? null : null;
  const selectedNode = selectedNodeId ? nodes.find((node) => node.id === selectedNodeId) ?? null : null;
  const completed = nodes.filter((node) => node.status === "已学完").length;
  const stageById = useMemo(
    () => new Map((visibleLayout?.stages ?? []).map((stage) => [stage.id, stage])),
    [visibleLayout],
  );

  return (
    <div className="flex h-full w-full min-w-0 flex-col">
      {!stacked && !fixedView && (
        <div
          role="group"
          aria-label="课程右栏视图切换"
          className="inline-flex shrink-0 gap-1 border-b px-3 py-2"
          style={{ borderColor: "var(--border)" }}
        >
          <button
            type="button"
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
            type="button"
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
        <div className="relative shrink-0 border-b px-3 py-2 text-xs" style={{ borderColor: "var(--border)" }}>
          <div className="flex items-center gap-2">
            <Search size={14} aria-hidden="true" className="shrink-0 text-secondary" />
            <input
              aria-label="搜索图谱节点"
              value={query}
              onChange={(event) => setQuery(event.target.value)}
              placeholder="搜索课时或能力"
              className="min-w-0 flex-1 bg-transparent outline-none"
            />
            {matching[0] && (
              <button type="button" className="shrink-0 text-[var(--link)] hover:underline" onClick={() => selectNode(matching[0].id)}>
                定位
              </button>
            )}
          </div>
          {query.trim() && (
            <div className="mt-1.5 flex flex-wrap gap-1" role="group" aria-label="图谱搜索结果">
              {matching.slice(0, 6).map((node) => (
                <button
                  key={node.id}
                  type="button"
                  onClick={() => selectNode(node.id)}
                  className="max-w-full break-words rounded border px-2 py-1 text-left text-[11px] hover:bg-[var(--muted)]"
                  style={{ borderColor: "var(--border)" }}
                >
                  {node.index}. {node.title}
                </button>
              ))}
              {matching.length === 0 && <span className="text-secondary">没有匹配的课时</span>}
            </div>
          )}
        </div>
      )}
      {course && !stacked && railView === "graph" && stageOptions.length > 0 && (
        <div className="flex shrink-0 items-center gap-2 border-b px-3 py-2 text-xs" style={{ borderColor: "var(--border)" }}>
          <label htmlFor="graph-stage-filter">学习阶段</label>
          <select
            id="graph-stage-filter"
            value={stageFilter ?? ""}
            onChange={(event) => {
              const value = event.target.value;
              setStageFilter(value ? Number(value) : null);
            }}
            className="rounded border bg-transparent px-2 py-1"
          >
            <option value="">全部阶段</option>
            {stageOptions.map((stage) => (
              <option key={stage} value={stage}>
                阶段 {stage}
              </option>
            ))}
          </select>
          {selectedNode && (
            <button type="button" className="ml-auto text-[var(--link)] hover:underline" onClick={() => focusLesson(selectedNode.id)}>
              聚焦当前节点
            </button>
          )}
        </div>
      )}

      <div className="relative min-h-0 flex-1 overflow-hidden">
        {stacked ? (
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
            {renderSurface()}
          </div>
        ) : (
          <>
            <div className={clsx("relative h-full w-full", railView !== "graph" && "hidden")}>
              {renderSurface()}
            </div>
            <div
              data-testid="course-outline"
              className={clsx("h-full overflow-y-auto py-1.5", railView !== "outline" && "hidden")}
            >
              <OutlineRows nodes={nodes} selectedNodeId={selectedNodeId} onSelect={selectNode} />
            </div>
          </>
        )}

        {loading && (
          <div role="status" className="absolute inset-0 z-20 flex items-center justify-center bg-surface-canvas text-muted">
            <Loader2 className="h-5 w-5 animate-spin" aria-hidden="true" />
            <span className="sr-only">正在加载课程路线…</span>
          </div>
        )}
        {!loading && error && (
          <div className="absolute inset-0 z-20 flex flex-col items-center justify-center gap-2 px-4 text-center">
            <AlertCircle className="h-5 w-5 text-danger" aria-hidden="true" />
            <p role="alert" className="max-w-full break-words text-xs text-danger">
              {error}
            </p>
          </div>
        )}
      </div>
    </div>
  );

  function renderSurface(): JSX.Element {
    return (
      <div
        ref={surfaceRef}
        data-testid="course-graph-canvas"
        className="relative h-full w-full overflow-hidden bg-dot-matrix bg-[var(--surface-canvas)] touch-none select-none"
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={finishDrag}
        onPointerCancel={finishDrag}
      >
        {visibleLayout && (
          <>
            <div
              data-testid="mindmap-world"
              className="absolute left-0 top-0 origin-top-left"
              style={{ transform: `translate(${pan.x}px, ${pan.y}px) scale(${zoom})` }}
            >
              <svg className="absolute left-0 top-0 overflow-visible" width="1" height="1" aria-hidden="true">
                {visibleLayout.stages.map((stage) => {
                  const active = selectedStageId === stage.id;
                  const rootStartX = visibleLayout.root.x + ROOT_W / 2;
                  const rootStartY = visibleLayout.root.y;
                  const stageStartX = stage.x + STAGE_W / 2;
                  return (
                    <g key={`root-${stage.id}`}>
                      <path
                        d={`M ${rootStartX} ${rootStartY} C ${rootStartX + 56} ${rootStartY}, ${stage.x - STAGE_W / 2 - 56} ${stage.y}, ${stage.x - STAGE_W / 2} ${stage.y}`}
                        fill="none"
                        stroke={active ? "var(--brand, #2563eb)" : "var(--border, #cbd5e1)"}
                        strokeWidth={active ? 2.4 : 1.6}
                      />
                      {stage.lessons.map((lesson) => {
                        const lessonActive = lesson.node.id === selectedNodeId;
                        return (
                          <path
                            key={`edge-${stage.id}-${lesson.node.id}`}
                            d={`M ${stageStartX} ${stage.y} C ${stageStartX + 44} ${stage.y}, ${lesson.x - LESSON_W / 2 - 44} ${lesson.y}, ${lesson.x - LESSON_W / 2} ${lesson.y}`}
                            fill="none"
                            stroke={lessonActive ? "var(--brand, #2563eb)" : active ? "var(--brand, #2563eb)" : "var(--border, #cbd5e1)"}
                            strokeOpacity={lessonActive || active ? 0.9 : 0.8}
                            strokeWidth={lessonActive ? 2.4 : 1.5}
                          />
                        );
                      })}
                    </g>
                  );
                })}
              </svg>

              {/* 根节点：课程主题 */}
              <div
                data-testid="mindmap-root"
                data-mindmap-node="true"
                className="absolute flex flex-col items-center justify-center rounded-2xl border-2 border-brand bg-brand/10 px-4 py-2 text-center shadow-sm"
                style={{
                  left: visibleLayout.root.x - ROOT_W / 2,
                  top: visibleLayout.root.y - ROOT_H / 2,
                  width: ROOT_W,
                  minHeight: ROOT_H,
                }}
              >
                <span className="max-w-full break-words text-sm font-semibold leading-5 text-brand-dark dark:text-[var(--link)]">
                  {course?.subject.name ?? "课程"}
                </span>
                <span className="mt-1 text-[11px] text-secondary">
                  {nodes.length} 课时 · {stages.length} 阶段 · 已学完 {completed}
                </span>
                <span className="mt-1.5 h-1 w-full overflow-hidden rounded-full bg-[var(--muted)]">
                  <span
                    className="block h-full rounded-full bg-brand"
                    style={{ width: `${nodes.length ? Math.round((completed / nodes.length) * 100) : 0}%` }}
                  />
                </span>
              </div>

              {/* 阶段节点 */}
              {visibleLayout.stages.map((stage) => {
                const stageSource = stages.find((source) => source.id === stage.id);
                const total = stageSource?.nodes.length ?? stage.lessons.length;
                const learned = (stageSource?.nodes ?? []).filter((node) => node.status === "已学完").length;
                const active = selectedStageId === stage.id;
                const accent = STAGE_COLORS[(stage.index - 1) % STAGE_COLORS.length];
                return (
                  <div
                    key={stage.id}
                    data-testid={`mindmap-stage-${stage.id}`}
                    data-stage-index={stage.index}
                    data-mindmap-node="true"
                    className={clsx(
                      "absolute rounded-xl border bg-surface-card shadow-sm transition-shadow",
                      active ? "border-brand shadow-md ring-1 ring-brand/30" : "",
                    )}
                    style={{
                      left: stage.x - STAGE_W / 2,
                      top: stage.y - STAGE_H / 2,
                      width: STAGE_W,
                      minHeight: STAGE_H,
                      borderColor: active ? undefined : "var(--border)",
                    }}
                  >
                    <button
                      type="button"
                      onClick={() => {
                        if (stageFilter != null) return;
                        setCollapsed((current) => ({ ...current, [stage.id]: !current[stage.id] }));
                      }}
                      aria-expanded={!stage.collapsed}
                      aria-label={`阶段 ${stage.index}${stage.collapsed ? " 已折叠，点击展开" : " 已展开，点击折叠"}`}
                      className="flex w-full items-start gap-1.5 px-3 pb-1 pt-2.5 text-left"
                      disabled={stageFilter != null}
                    >
                      <span className="mt-0.5 shrink-0 text-secondary" aria-hidden="true">
                        {stage.collapsed ? <ChevronRight size={14} /> : <ChevronDown size={14} />}
                      </span>
                      <span className="min-w-0 flex-1">
                        <span className="flex items-center gap-1.5">
                          <span className="h-2 w-2 shrink-0 rounded-full" style={{ background: accent, boxShadow: "inset 0 0 0 1px rgba(15,23,42,.18)" }} />
                          <span className="text-xs font-semibold">阶段 {stage.index}</span>
                          <span className="ml-auto shrink-0 text-[10px] text-secondary">
                            {learned}/{total}
                          </span>
                        </span>
                        {stage.deliverable && (
                          <span className="mt-1 block break-words text-[11px] leading-4 text-secondary" title={stage.deliverable}>
                            {stage.deliverable}
                          </span>
                        )}
                        {stage.collapsed && total > 0 && (
                          <span className="mt-1 block text-[10px] text-secondary">已折叠 {total} 课时</span>
                        )}
                      </span>
                    </button>
                    {!stage.collapsed && total > 0 && (
                      <span className="mx-3 mb-2 block h-1 overflow-hidden rounded-full bg-[var(--muted)]">
                        <span className="block h-full rounded-full bg-brand" style={{ width: `${Math.round((learned / total) * 100)}%` }} />
                      </span>
                    )}
                  </div>
                );
              })}

              {/* 课时节点：真实按钮，长标题自然换行不截断 */}
              {[...visibleLayout.lessons.values()].map((lesson) => {
                const node = lesson.node;
                const active = node.id === selectedNodeId;
                const searchHit = query.trim() !== "" && matching.some((item) => item.id === node.id);
                return (
                  <button
                    key={node.id}
                    type="button"
                    data-testid={`graph-node-${node.id}`}
                    data-mindmap-node="true"
                    data-node-id={node.id}
                    aria-label={`第 ${node.index} 课：${node.title}`}
                    aria-pressed={active}
                    onClick={(event) => {
                      event.stopPropagation();
                      selectNode(node.id);
                    }}
                    className={clsx(
                      "absolute flex flex-col items-start gap-1 rounded-xl border bg-surface-card px-3 py-2 text-left shadow-sm transition-shadow hover:shadow-md",
                      active ? "border-brand ring-2 ring-brand/30" : "",
                      searchHit && !active ? "border-brand/60" : "",
                    )}
                    style={{
                      left: lesson.x - LESSON_W / 2,
                      top: lesson.y - LESSON_H / 2,
                      width: LESSON_W,
                      minHeight: LESSON_H,
                      borderColor: active ? undefined : "var(--border)",
                      borderLeftWidth: 4,
                      borderLeftColor: STATUS_FILL[node.status] ?? STATUS_FILL["未开始"],
                    }}
                  >
                    <span className="flex w-full items-center gap-1.5">
                      <span
                        className="h-2 w-2 shrink-0 rounded-full"
                        style={{ background: STATUS_FILL[node.status] ?? STATUS_FILL["未开始"] }}
                        aria-hidden="true"
                      />
                      <span className="shrink-0 text-[11px] font-medium text-secondary">{node.index}.</span>
                      <span className="min-w-0 flex-1 break-words text-[13px] font-medium leading-[18px]">{node.title}</span>
                    </span>
                    <span className="flex w-full flex-wrap items-center gap-1.5">
                      <span
                        className="rounded px-1.5 py-0.5 text-[10px] font-medium"
                        style={{ background: KIND_FILL[node.kind] ?? KIND_FILL["概念"], color: "#0b0f19" }}
                      >
                        {node.kind}
                      </span>
                      <span className="text-[10px] text-secondary">{node.status}</span>
                      {node.published === false && <span className="text-[10px] text-secondary">待发布</span>}
                    </span>
                  </button>
                );
              })}
            </div>

            {/* 画布控件 */}
            <div className="absolute bottom-3 right-3 z-10 flex flex-col gap-1.5">
              <button
                type="button"
                onClick={() => zoomAroundCenter(1.15)}
                aria-label="放大图谱"
                title="放大图谱"
                className="flex h-8 w-8 items-center justify-center rounded-lg border bg-surface-card text-secondary shadow-sm transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                style={{ borderColor: "var(--border)" }}
              >
                <Plus className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => zoomAroundCenter(1 / 1.15)}
                aria-label="缩小图谱"
                title="缩小图谱"
                className="flex h-8 w-8 items-center justify-center rounded-lg border bg-surface-card text-secondary shadow-sm transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                style={{ borderColor: "var(--border)" }}
              >
                <Minus className="h-4 w-4" />
              </button>
              <button
                type="button"
                onClick={() => {
                  manualRef.current = false;
                  fitView();
                }}
                data-testid="mindmap-fit"
                aria-label="重置图谱视口"
                title="适应画布"
                className="flex h-8 w-8 items-center justify-center rounded-lg border bg-surface-card text-secondary shadow-sm transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                style={{ borderColor: "var(--border)" }}
              >
                <Maximize2 className="h-4 w-4" />
              </button>
            </div>
            <div
              className="pointer-events-none absolute left-3 top-3 z-10 flex max-w-[calc(100%-1.5rem)] flex-wrap items-center gap-x-2 gap-y-1 rounded-lg border bg-[var(--surface-card)]/90 px-2 py-1 text-[10px] shadow-sm"
              style={{ borderColor: "var(--border)" }}
            >
              <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-full" style={{ background: STATUS_FILL["未开始"] }} />未开始</span>
              <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-full" style={{ background: STATUS_FILL["学习中"] }} />学习中</span>
              <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-full" style={{ background: STATUS_FILL["已学完"] }} />已学完</span>
              <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-full" style={{ background: KIND_FILL["概念"] }} />概念</span>
              <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-full" style={{ background: KIND_FILL["实操"] }} />实操</span>
              <span className="inline-flex items-center gap-1"><i className="h-2 w-2 rounded-full" style={{ background: KIND_FILL["实验"] }} />实验</span>
            </div>
          </>
        )}
      </div>
    );
  }
}
