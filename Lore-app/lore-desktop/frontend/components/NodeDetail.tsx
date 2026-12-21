"use client";

import { useEffect, useState } from "react";
import {
  ExternalLink,
  Loader2,
} from "lucide-react";
import Link from "next/link";
import { courseURL } from "@/lib/courseRoutes";
import { api } from "@/lib/api";
import { LessonAction } from "./LessonMaterials";

export {LessonAction} from "./LessonMaterials";
import type {
  GraphNode,
  MisconceptionItem,
  NodeKind,
  NodeStatus,
} from "@/lib/types";

const KIND_STYLE: Record<NodeKind, string> = {
  概念: "#14b8a6",
  实操: "#3b82f6",
  实验: "#f59e0b",
};

const STATUS_COLOR: Record<NodeStatus, string> = {
  未开始: "#9aa5a1",
  学习中: "#3b82f6",
  已学完: "#22c55e",
};

interface NodeDetailProps {
  slug: string;
  node: GraphNode;
  /** 会话级工作区（null = 默认）：读课件/写进度/读误解都落到它 */
  workspace: string | null;
  nodeTitles: Record<string, string>;
  courseView: "outline" | "graph";
  onProgress?: (node: GraphNode) => void;
}

export function NodeDetail({ slug, node, workspace, nodeTitles, courseView, onProgress }: NodeDetailProps) {
  const [notes, setNotes] = useState(node.notes ?? "");
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setNotes(node.notes ?? "");
    setSaved(false);
    setError("");
  }, [node.id, node.notes]);

  async function saveProgress(payload: {status?: NodeStatus; notes?: string}) {
    setSaving(true);
    setSaved(false);
    setError("");
    try {
      const result = await api.updateNodeProgress(slug, node.id, payload, workspace);
      onProgress?.(result.node);
      setNotes(result.node.notes ?? "");
      setSaved(true);
    } catch (err) {
      setError(err instanceof Error ? err.message : "进度保存失败。");
    } finally {
      setSaving(false);
    }
  }

  const target = {slug, id: node.id, title: node.title, workspace, courseView};
  return (
    <div className="node-detail flex h-full flex-col overflow-hidden">
      <div className="flex-1 overflow-y-auto px-4 py-5 sm:px-7">
        <div className="mb-1 flex items-center gap-2">
          <span className="text-xs opacity-50">#{node.index}</span>
          <span
            className="rounded px-1.5 py-0.5 text-[11px] text-white"
            style={{ background: KIND_STYLE[node.kind] ?? "#6b7280" }}
          >
            {node.kind}
          </span>
          <span
            data-testid="node-status-badge"
            className="rounded px-1.5 py-0.5 text-[11px] text-white"
            style={{ background: STATUS_COLOR[node.status] ?? "#6b7280" }}
          >
            {node.status}
          </span>
        </div>
        <LessonAction key={JSON.stringify([workspace,slug,node.id])} target={target} showLinks={false}/>

        {node.objective && <Section label="目标"><p className="text-sm leading-relaxed">{node.objective}</p></Section>}
        {node.problem && <Section label="要解决的问题"><p className="text-sm leading-relaxed">{node.problem}</p></Section>}
        <details className="mb-4 rounded-xl border p-3" open={!!node.notes}>
          <summary className="cursor-pointer text-sm font-medium text-[var(--link)]">学习进度与笔记</summary>
          <div data-testid="node-next-statuses" className="mt-3 flex flex-wrap gap-2">
            {node.next_statuses.map(status => (
              <button
                key={status}
                type="button"
                disabled={saving}
                className="rounded-lg border px-3 py-1.5 text-xs font-medium hover:bg-[var(--muted)] disabled:cursor-not-allowed disabled:opacity-50"
                style={{ borderColor: "var(--border)" }}
                onClick={() => void saveProgress({status})}
              >
                {status}
              </button>
            ))}
            {!node.next_statuses.length && <span className="text-xs opacity-60">当前状态已是最新</span>}
          </div>
          <label className="mt-3 block text-xs font-medium opacity-50" htmlFor="node-progress-notes">学习笔记</label>
          <textarea
            id="node-progress-notes"
            className="mt-1 min-h-20 w-full resize-y rounded-lg border bg-transparent px-2.5 py-2 text-sm leading-5"
            style={{ borderColor: "var(--border)" }}
            placeholder="记录你的理解、卡点…"
            value={notes}
            disabled={saving}
            onChange={event => { setNotes(event.target.value); setSaved(false); }}
          />
          <div className="mt-2 flex min-h-7 items-center gap-2">
            <button
              type="button"
              disabled={saving || notes === (node.notes ?? "")}
              className="rounded-lg bg-brand px-3 py-1.5 text-xs font-medium text-white disabled:cursor-not-allowed disabled:opacity-50"
              onClick={() => void saveProgress({notes})}
            >
              {saving ? "保存中…" : "保存进度"}
            </button>
            {saved && <span role="status" className="text-xs text-emerald-600">已保存</span>}
            {error && <span role="alert" className="min-w-0 break-words text-xs text-danger">{error}</span>}
          </div>
        </details>

        {node.prerequisites.length > 0 && (
          <Section label="前置节点">
            <div className="flex flex-wrap gap-1.5">
              {node.prerequisites.map((p) => (
                <Link
                  key={p}
                  href={courseURL(slug, workspace, p, courseView)}
                  className="rounded-full border px-2 py-0.5 text-xs hover:bg-[var(--muted)]"
                  style={{ borderColor: "var(--border)" }}
                >
                  {nodeTitles[p] || p}
                </Link>
              ))}
            </div>
          </Section>
        )}

        {node.concepts.length > 0 && (
          <Section label="核心概念">
            <div className="flex flex-wrap gap-1.5">
              {node.concepts.map((c) => (
                <span
                  key={c}
                  className="rounded-full px-2 py-0.5 text-xs"
                  style={{ background: "var(--muted)" }}
                >
                  {c}
                </span>
              ))}
            </div>
          </Section>
        )}

        {node.resources.length > 0 && (
          <Section label="学习资源">
            <ul className="flex flex-col gap-1.5">
              {node.resources.map((r, i) => (
                <li key={i} className="flex items-start gap-1.5 text-sm">
                  {r.type && (
                    <span
                      className="mt-0.5 shrink-0 rounded px-1 text-[10px]"
                      style={{ background: "var(--muted)" }}
                    >
                      {r.type}
                    </span>
                  )}
                  {r.url ? (
                    <a
                      href={r.url}
                      target="_blank"
                      rel="noreferrer"
                      className="inline-flex items-center gap-1 text-brand-light hover:underline"
                    >
                      {r.title}
                      <ExternalLink className="h-3 w-3 shrink-0" />
                    </a>
                  ) : (
                    <span>{r.title}</span>
                  )}
                </li>
              ))}
            </ul>
          </Section>
        )}

        {node.practice && (
          <Section label="练习">
            <p className="text-sm leading-relaxed">{node.practice}</p>
          </Section>
        )}

        {node.pitfalls.length > 0 && (
          <Section label="易错点">
            <ul className="list-disc pl-5 text-sm leading-relaxed">
              {node.pitfalls.map((p, i) => (
                <li key={i}>{p}</li>
              ))}
            </ul>
          </Section>
        )}

        {node.realworld && (
          <Section label="真实世界">
            <p className="text-sm leading-relaxed">{node.realworld}</p>
          </Section>
        )}

        {/* 本节点误解（概念本的节点维度入口，2026-10-04 连贯化拍板） */}
        <NodeMisconceptions slug={slug} nodeId={node.id} workspace={workspace} />
      </div>

    </div>
  );
}

const MISCONCEPTION_IMPORTANCE_LABEL: Record<string, string> = {
  high: "高",
  medium: "中",
  low: "低",
};

/** 本节点误解：概念本的节点维度入口（列出条目 + 带参跳转概念本管理）。 */
function NodeMisconceptions({
  slug,
  nodeId,
  workspace,
}: {
  slug: string;
  nodeId: string;
  workspace: string | null;
}) {
  const [items, setItems] = useState<MisconceptionItem[] | null>(null);

  useEffect(() => {
    let alive = true;
    setItems(null);
    api
      .listMisconceptions(slug, { node_id: nodeId }, workspace)
      .then((res) => {
        if (alive) setItems(res.items);
      })
      .catch(() => {
        if (alive) setItems([]);
      });
    return () => {
      alive = false;
    };
  }, [slug, nodeId, workspace]);

  const misconceptionsHref = `/misconceptions?subject=${encodeURIComponent(slug)}&node=${encodeURIComponent(nodeId)}${
    workspace ? `&workspace=${encodeURIComponent(workspace)}` : ""
  }`;

  return (
    <div className="mt-4 flex flex-col gap-2 rounded-xl border p-3" style={{ borderColor: "var(--border)" }}>
      <div className="flex items-center justify-between gap-2">
        <span className="text-sm font-medium">本节点误解</span>
        <a
          href={misconceptionsHref}
          className="flex shrink-0 items-center gap-1 text-xs text-brand-light hover:underline"
          title="在概念本中查看与管理"
        >
          概念本
          <ExternalLink className="h-3 w-3" />
        </a>
      </div>
      {items === null && (
        <span className="flex items-center gap-1.5 text-xs opacity-50">
          <Loader2 className="h-3 w-3 animate-spin" /> 读取中…
        </span>
      )}
      {items !== null && items.length === 0 && (
        <span className="text-xs opacity-40">本节点暂无误解记录</span>
      )}
      {items !== null && items.length > 0 && (
        <ul className="flex flex-col gap-1.5">
          {items.map((item) => (
            <li
              key={item.id}
              className="rounded-lg px-2 py-1.5 text-xs"
              style={{ background: "var(--muted)" }}
            >
              <div className="flex items-center gap-1.5">
                <span className="shrink-0 rounded px-1 text-[10px] font-medium opacity-70">
                  {MISCONCEPTION_IMPORTANCE_LABEL[item.importance] ?? item.importance}
                </span>
                <span className="min-w-0 flex-1 truncate font-medium" title={item.topic}>
                  {item.topic}
                </span>
              </div>
              <p className="mt-0.5 line-clamp-2 opacity-70">{item.misunderstanding}</p>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

function Section({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="mb-3.5">
      <div className="mb-1 text-xs font-medium opacity-50">{label}</div>
      {children}
    </div>
  );
}
