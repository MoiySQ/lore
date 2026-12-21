"use client";

import { useEffect, useRef, useState } from "react";
import { Download, Layers3, Loader2, Plus } from "lucide-react";
import { api } from "@/lib/api";
import type { TestConnectionPayload } from "@/lib/types";

export type CatalogModel = {id: string; display_name: string};
type Connection = Omit<TestConnectionPayload, "model">;

export function ModelCatalog({connection, existing, onImport, onAdd}: {
  connection: Connection;
  existing: string[];
  onImport: (models: CatalogModel[]) => void;
  onAdd: () => void;
}) {
  const [catalog, setCatalog] = useState<Awaited<ReturnType<typeof api.discoverModels>>>();
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const current = useRef<AbortController | null>(null);
  const {base_url, api_format, api_key, provider_id} = connection;

  useEffect(() => {
    setCatalog(undefined);
    setSelected([]);
    setQuery("");
    setError("");
    setLoading(false);
    return () => current.current?.abort();
  }, [base_url, api_format, api_key, provider_id]);

  async function pull() {
    current.current?.abort();
    const controller = new AbortController();
    current.current = controller;
    setError("");
    setCatalog(undefined);
    setSelected([]);
    setQuery("");
    setLoading(true);
    try {
      const result = await api.discoverModels(connection, controller.signal);
      if (!controller.signal.aborted) setCatalog(result);
    } catch (err) {
      if (!controller.signal.aborted) setError(err instanceof Error ? err.message : "暂时无法拉取模型。");
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  }

  const term = query.trim().toLowerCase();
  const matches = catalog?.models.filter(model => `${model.id} ${model.display_name}`.toLowerCase().includes(term)) ?? [];
  const choices = catalog?.models.filter(model => selected.includes(model.id) && !existing.includes(model.id)) ?? [];

  return <div className="space-y-3">
    <div className="flex flex-wrap items-center gap-2">
      <h3 id="provider-models" className="mr-auto flex items-center gap-2 text-base font-semibold">
        <Layers3 className="size-4 text-[var(--link)]" aria-hidden="true"/>模型库
        <span className="rounded-md bg-[var(--muted)] px-1.5 py-0.5 text-xs font-normal tabular-nums">{existing.length}</span>
      </h3>
      <button type="button" disabled={loading || !base_url.trim()} onClick={() => void pull()}
        className="inline-flex min-h-9 items-center gap-1.5 rounded-lg border px-2.5 text-sm hover:bg-[var(--muted)] disabled:opacity-50">
        {loading ? <Loader2 size={15} className="animate-spin"/> : <Download size={15}/>}
        {loading ? "正在拉取模型…" : catalog ? "刷新上游模型" : "拉取上游模型"}
      </button>
      <button type="button" onClick={onAdd} title="添加模型"
        className="inline-flex min-h-9 items-center gap-1 rounded-lg border px-2.5 text-sm text-[var(--link)] hover:bg-[var(--muted)]">
        <Plus size={15} aria-hidden="true"/>添加模型
      </button>
    </div>
    {error && <p role="alert" className="text-xs text-danger">{error}</p>}
    {catalog && <div className="space-y-3 rounded-xl border border-[var(--border)] p-3">
      <p className="text-xs opacity-70">{catalog.models.length ? `上游返回 ${catalog.models.length} 个模型。添加后可测试所选接口是否支持。` : "上游没有返回可选模型。"}
        {catalog.truncated && " 列表可能还有更多模型，可手动添加。"}</p>
      {catalog.models.length > 0 && <>
        <input type="search" aria-label="搜索上游模型" placeholder="搜索模型名称或 ID" value={query}
          onChange={event => setQuery(event.target.value)}
          className="w-full rounded-lg border border-[var(--border)] bg-transparent px-3 py-2 text-sm"/>
        <div className="max-h-56 overflow-y-auto">
          {matches.slice(0, 150).map(model => {
            const added = existing.includes(model.id);
            return <label key={model.id} className="flex items-start gap-2 rounded-lg px-2 py-2 text-xs hover:bg-[var(--muted)]">
              <input type="checkbox" className="mt-0.5" checked={added || selected.includes(model.id)} disabled={added}
                onChange={event => {
                  const checked = event.target.checked;
                  setSelected(items => checked ? [...items, model.id] : items.filter(id => id !== model.id));
                }}/>
              <span className="min-w-0 break-all">{model.display_name && <strong className="block">{model.display_name}</strong>}{model.id}{added && " · 已添加"}</span>
            </label>;
          })}
          {matches.length === 0 && <p className="px-2 py-2 text-xs opacity-70">没有符合搜索条件的模型。</p>}
          {matches.length > 150 && <p className="px-2 py-2 text-xs opacity-70">显示前 150 个结果，可继续缩小搜索范围。</p>}
        </div>
        <button type="button" disabled={!choices.length} onClick={() => {onImport(choices); setSelected([]);}}
          className="rounded-lg bg-brand px-3 py-2 text-xs font-medium text-white disabled:opacity-50">添加已选模型（{choices.length}）</button>
      </>}
    </div>}
  </div>;
}
