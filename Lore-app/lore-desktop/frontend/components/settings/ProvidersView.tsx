"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import clsx from "clsx";
import {
  Cable,
  Layers3,
  SlidersHorizontal,
  Check,
  Eye,
  EyeOff,
  Loader2,
  MoreHorizontal,
  Pencil,
  Plus,
  Search,
  Trash2,
  Undo2,
  Zap,
} from "lucide-react";
import { api, ApiError } from "@/lib/api";
import type {
  ActiveProvider,
  ApiFormat,
  AppSettings,
  ProviderEntry,
  ProviderKind,
  ProviderModel,
} from "@/lib/types";
import { EnableSwitch, ModelEditDialog } from "./ModelEditDialog";
import { ModelCatalog } from "./ModelCatalog";

export const PROVIDER_PRESETS = [
  { key: "deepseek", name: "DeepSeek", base_url: "https://api.deepseek.com" },
  { key: "siliconflow", name: "SiliconFlow", base_url: "https://api.siliconflow.cn/v1" },
  { key: "dashscope", name: "DashScope", base_url: "https://dashscope.aliyuncs.com/compatible-mode/v1" },
  { key: "openai", name: "OpenAI", base_url: "https://api.openai.com/v1" },
] as const;

const API_FORMAT_LABEL: Record<ApiFormat, string> = {
  openai_chat: "OpenAI 兼容 Chat Completions",
  openai_responses: "OpenAI Responses",
  anthropic: "Anthropic Messages",
};
const API_KEY_MASK = "********";

const API_FORMAT_BADGE: Record<ApiFormat, { label: string; className: string }> = {
  openai_chat: { label: "Chat", className: "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400" },
  openai_responses: { label: "Responses", className: "bg-sky-500/15 text-sky-600 dark:text-sky-400" },
  anthropic: { label: "Anthropic", className: "bg-amber-500/15 text-amber-600 dark:text-amber-400" },
};

interface ProviderDraft {
  id: string;
  kind: ProviderKind;
  preset_key: string | null;
  name: string;
  base_url: string;
  api_key: string;
  api_format: ApiFormat;
  models: ProviderModel[];
  has_key: boolean;
  created_at: string;
  isNew: boolean;
  enabled: boolean;
}

interface ModelTestState {
  status: "pending" | "ok" | "error";
  latency_ms?: number;
  family?: string;
  cached?: boolean;
  message?: string;
}

function defaultModel(name: string): ProviderModel {
  return {
    name,
    display_name: "",
    modalities: null,
    context_window: null,
    max_output_tokens: null,
    reasoning: null,
    // 工具调用默认对所有模型开启（2026-10-04）
    capabilities: { tool_call: true, json_schema_output: false, native_web_search: false },
    enabled: true,
  };
}

function modelVariant(model: ProviderModel | null | undefined): string | null {
  const reasoning = model?.reasoning;
  if (!reasoning?.enabled) return null;
  return reasoning.default_variant ?? null;
}

function normalizeModel(model: ProviderModel): ProviderModel {
  const reasoning = model.reasoning;
  return {
    name: model.name,
    display_name: model.display_name ?? "",
    modalities: model.modalities ?? null,
    context_window: model.context_window ?? null,
    max_output_tokens: model.max_output_tokens ?? null,
    reasoning: reasoning
      ? {
          enabled: reasoning.enabled ?? false,
          variants: (reasoning.variants ?? []).map((item) => String(item)),
          default_variant: reasoning.default_variant ?? null,
        }
      : null,
    capabilities: model.capabilities
      ? {
          tool_call: model.capabilities.tool_call ?? true,
          json_schema_output: model.capabilities.json_schema_output ?? false,
          native_web_search: model.capabilities.native_web_search ?? false,
        }
      : null,
    enabled: model.enabled ?? true,
  };
}

function toDraft(entry: ProviderEntry, isNew: boolean): ProviderDraft {
  return {
    id: entry.id,
    kind: entry.kind,
    preset_key: entry.preset_key,
    name: entry.name,
    base_url: entry.base_url,
    api_key: entry.api_key,
    api_format: entry.api_format,
    models: entry.models.map(normalizeModel),
    has_key: entry.has_key,
    created_at: entry.created_at,
    isNew,
    enabled: entry.enabled ?? true,
  };
}

function activeForProvider(provider: ProviderEntry): ActiveProvider {
  const model = provider.models.find((m) => m.enabled ?? true) ?? null;
  return {
    provider_id: provider.id,
    model: model?.name ?? "",
    reasoning_variant: modelVariant(model),
  };
}

function newProviderId(): string {
  if (typeof crypto !== "undefined" && "randomUUID" in crypto) {
    return crypto.randomUUID();
  }
  return `p-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`;
}

function cleanModels(models: ProviderModel[]): ProviderModel[] {
  return models
    .map((m) => normalizeModel({ ...m, name: m.name.trim() }))
    .filter((m) => m.name.length > 0);
}

function formatContextWindow(value: number): string {
  if (value >= 1_000_000) {
    const millions = value / 1_000_000;
    return `${Number.isInteger(millions) ? millions : millions.toFixed(1)}M`;
  }
  if (value >= 1_000) return `${Math.round(value / 1_000)}K`;
  return String(value);
}

function FormatBadge({ format }: { format: ApiFormat }) {
  const badge = API_FORMAT_BADGE[format];
  return (
    <span
      className={clsx("rounded px-1.5 py-0.5 text-[10px] font-medium", badge.className)}
      title={API_FORMAT_LABEL[format]}
    >
      {badge.label}
    </span>
  );
}

function ModelBadge({
  children,
  title,
  testId,
}: {
  children: React.ReactNode;
  title?: string;
  testId?: string;
}) {
  return (
    <span
      data-testid={testId}
      className="rounded bg-[var(--muted)] px-1.5 py-0.5 text-[10px] opacity-70"
      title={title}
    >
      {children}
    </span>
  );
}

export function ProvidersView() {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [adding, setAdding] = useState(false);
  const [query, setQuery] = useState("");
  const [draft, setDraft] = useState<ProviderDraft | null>(null);
  const [apiKeyInput, setApiKeyInput] = useState("");
  const [showApiKey, setShowApiKey] = useState(false);
  const [apiKeyRevealing, setApiKeyRevealing] = useState(false);
  const [apiKeyRevealError, setApiKeyRevealError] = useState<string | null>(null);
  // 实时生效：所有编辑走防抖落盘，状态只用于头部反馈（无需「保存」按钮）
  const [saveState, setSaveState] = useState<"idle" | "saving" | "saved">("idle");
  const [actionError, setActionError] = useState<string | null>(null);
  const [settingsConflict, setSettingsConflict] = useState(false);
  const [menuOpen, setMenuOpen] = useState(false);
  const [editingIndex, setEditingIndex] = useState<number | null>(null);
  const [modelTests, setModelTests] = useState<Record<number, ModelTestState>>({});

  // 防抖落盘要读最新值：state 在事件回调里可能还是旧的，统一用 ref 兜住
  const settingsRef = useRef<AppSettings | null>(null);
  settingsRef.current = settings;
  const draftRef = useRef<ProviderDraft | null>(null);
  draftRef.current = draft;
  const apiKeyRef = useRef("");
  apiKeyRef.current = apiKeyInput;
  const showApiKeyRef = useRef(false);
  showApiKeyRef.current = showApiKey;
  const saveTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const savedFlashRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const saveQueueRef = useRef<Promise<{settings: AppSettings} | undefined>>(Promise.resolve(undefined));
  const modelTestRequests = useRef(new Map<number, AbortController>());

  const clearModelTests = useCallback(() => {
    for (const request of modelTestRequests.current.values()) request.abort();
    modelTestRequests.current.clear();
    setModelTests({});
  }, []);

  useEffect(() => {
    const requests = modelTestRequests.current;
    return () => {
      for (const request of requests.values()) request.abort();
      requests.clear();
    };
  }, []);

  const flashSaved = useCallback(() => {
    setSaveState("saved");
    if (savedFlashRef.current) clearTimeout(savedFlashRef.current);
    savedFlashRef.current = setTimeout(() => setSaveState("idle"), 1600);
  }, []);

  const clearEditorState = useCallback(() => {
    setMenuOpen(false);
    setEditingIndex(null);
    clearModelTests();
    showApiKeyRef.current = false;
    setShowApiKey(false);
    setApiKeyRevealing(false);
    setApiKeyRevealError(null);
  }, [clearModelTests]);

  const load = useCallback(
    async (preferId?: string, keepDraft = false) => {
      try {
        const s = await api.getSettings();
        settingsRef.current = s;
        saveQueueRef.current = Promise.resolve(undefined);
        setSettings(s);
        setLoadError(null);
        setSettingsConflict(false);
        setActionError(null);
        if (keepDraft) return;
        const target = preferId || s.active.provider_id || s.providers[0]?.id || null;
        const entry = s.providers.find((p) => p.id === target) ?? s.providers[0] ?? null;
        setSelectedId(entry?.id ?? null);
        setDraft(entry ? toDraft(entry, false) : null);
        setApiKeyInput(entry?.api_key ?? "");
        clearEditorState();
      } catch (err) {
        setLoadError(err instanceof Error ? err.message : String(err));
      }
    },
    [clearEditorState],
  );

  useEffect(() => {
    void load();
  }, [load]);

  /**
   * 即时落盘：把当前（或显式传入的）草稿合并进 providers 后 PUT。
   * 不回读 settings，避免把用户正在输入的内容冲掉；本地状态即权威。
   */
  const saveDraft = useCallback(
    async (
      opts: { draftOverride?: ProviderDraft; active?: ActiveProvider; apiKey?: string } = {},
    ): Promise<boolean> => {
      const current = opts.draftOverride ?? draftRef.current;
      const s = settingsRef.current;
      if (!current || !s) return true;
      if (saveTimerRef.current) {
        clearTimeout(saveTimerRef.current);
        saveTimerRef.current = null;
      }
      if (!current.name.trim()) {
        setActionError("请填写提供商名称");
        return false;
      }
      const key = opts.apiKey ?? apiKeyRef.current;
      const cleaned = cleanModels(current.models);
      let providers = s.providers;
      let active = opts.active ?? s.active;
      const entry: ProviderEntry = {
        id: current.id,
        name: current.name.trim(),
        kind: current.kind,
        preset_key: current.preset_key,
        base_url: current.base_url.trim(),
        api_key: key || current.api_key,
        has_key: current.has_key || key.length > 0,
        api_format: current.api_format,
        models: cleaned,
        created_at: current.created_at,
        enabled: current.enabled,
      };
      providers = current.isNew
        ? [...providers.filter((p) => p.id !== current.id), entry]
        : providers.map((p) => (p.id === current.id ? entry : p));
      // 当前使用中的模型被删掉时顺延到该提供商的第一个模型（没有则回退到其它可用提供商）
      if (active.provider_id === current.id &&
          (!current.enabled || !cleaned.some(model => model.name === active.model && model.enabled !== false))) {
        const usable = cleaned.filter(m => m.enabled !== false);
        if (current.enabled && usable.length > 0) {
          active = {
            provider_id: current.id,
            model: usable[0].name,
            reasoning_variant: modelVariant(usable[0]),
          };
        } else {
          const fallback = providers.find(
            (p) =>
              p.id !== current.id &&
              (p.enabled ?? true) &&
              p.models.some((m) => m.enabled ?? true),
          );
          active = fallback ? activeForProvider(fallback) : { provider_id: "", model: "" };
        }
      }
      settingsRef.current = {...s, providers, active};
      setSettings(settingsRef.current);
      setActionError(null);
      if (savedFlashRef.current) clearTimeout(savedFlashRef.current);
      setSaveState("saving");
      const request = saveQueueRef.current.then(previous =>
        api.saveSettings({ providers, active, expected_revision: previous?.settings.revision ?? s.revision }));
      saveQueueRef.current = request;
      try {
        const {settings: saved} = await request;
        if (saveQueueRef.current === request) {
          const confirmed = saved.providers.find(provider => provider.id === current.id);
          if (saved) {
            settingsRef.current = saved;
            setSettings(saved);
          }
          setDraft(value => {
            if (!value || value.id !== current.id || value.base_url.trim() !== entry.base_url ||
                value.api_format !== entry.api_format) return value;
            return {
              ...value,
              isNew: false,
              api_key: confirmed?.api_key ?? "",
              has_key: !!confirmed?.has_key,
              enabled: value.enabled === entry.enabled ? (confirmed?.enabled ?? value.enabled) : value.enabled,
            };
          });
          if (draftRef.current?.id === current.id && draftRef.current.base_url.trim() === entry.base_url &&
              draftRef.current.api_format === entry.api_format) {
            setApiKeyInput(value => {
              // 后端回包会把已保存的明文重新掩码。用户主动查看时，
              // 保留当前明文，避免一次自动保存把界面“自己隐藏”。
              if (showApiKeyRef.current && value === key) return value;
              return value === key ? confirmed?.api_key ?? "" : value;
            });
          }
          flashSaved();
        }
        return true;
      } catch (err) {
        if (saveQueueRef.current === request) {
          saveQueueRef.current = Promise.resolve(undefined);
          setSaveState("idle");
          setSettingsConflict(err instanceof ApiError && err.status === 409);
          setActionError(err instanceof Error ? err.message : String(err));
        }
        return false;
      }
    },
    [flashSaved],
  );

  // 防抖落盘：编辑期间合并请求；切换提供商 / 卸载前用 flushSave 立即落盘
  const scheduleSave = useCallback(() => {
    if (saveTimerRef.current) clearTimeout(saveTimerRef.current);
    saveTimerRef.current = setTimeout(() => {
      saveTimerRef.current = null;
      void saveDraft();
    }, 500);
  }, [saveDraft]);

  const flushSave = useCallback(async (): Promise<boolean> => {
    if (!saveTimerRef.current) {
      try { await saveQueueRef.current; return true; } catch { return false; }
    }
    clearTimeout(saveTimerRef.current);
    saveTimerRef.current = null;
    return saveDraft();
  }, [saveDraft]);

  // 卸载（含切页）时把挂起的防抖改动落盘
  useEffect(
    () => () => {
      if (saveTimerRef.current) {
        clearTimeout(saveTimerRef.current);
        saveTimerRef.current = null;
        void saveDraft();
      }
      if (savedFlashRef.current) clearTimeout(savedFlashRef.current);
    },
    [saveDraft],
  );

  const selectProvider = async (id: string) => {
    if (!adding && id === selectedId) return;
    if (!await flushSave()) return;
    clearEditorState();
    setAdding(false);
    setActionError(null);
    const entry = settingsRef.current?.providers.find((p) => p.id === id) ?? null;
    setSelectedId(entry ? id : null);
    setDraft(entry ? toDraft(entry, false) : null);
    setApiKeyInput(entry?.api_key ?? "");
    setApiKeyRevealError(null);
  };

  const openAdd = async () => {
    if (adding) return;
    if (!await flushSave()) return;
    clearEditorState();
    setActionError(null);
    setAdding(true);
  };

  const createProvider = (presetKey: string) => {
    if (!settings) return;
    const id = newProviderId();
    const now = new Date().toISOString();
    let entry: ProviderEntry;
    if (presetKey === "custom") {
      entry = {
        id,
        name: "自定义提供商",
        kind: "custom",
        preset_key: null,
        base_url: "",
        api_key: "",
        has_key: false,
        api_format: "openai_chat",
        models: [],
        created_at: now,
        enabled: true,
      };
    } else {
      const preset = PROVIDER_PRESETS.find((p) => p.key === presetKey);
      if (!preset) return;
      entry = {
        id,
        name: preset.name,
        kind: "preset",
        preset_key: preset.key,
        base_url: preset.base_url,
        api_key: "",
        has_key: false,
        api_format: "openai_chat",
        models: [],
        created_at: now,
        enabled: true,
      };
    }
    setSettings((s) => (s ? { ...s, providers: [...s.providers, entry] } : s));
    clearEditorState();
    setAdding(false);
    setSelectedId(id);
    const nextDraft = toDraft(entry, true);
    setDraft(nextDraft);
    setApiKeyInput("");
    setActionError(null);
    setApiKeyRevealError(null);
    // 新提供商立即落盘（否则切换后本地状态与磁盘不一致）
    void saveDraft({ draftOverride: nextDraft, apiKey: "" });
  };

  const updateDraft = (patch: Partial<ProviderDraft>) => {
    const endpointChanged = !!draft && (
      (patch.base_url !== undefined && patch.base_url.trim().replace(/\/+$/, "") !== draft.base_url.trim().replace(/\/+$/, ""))
      || (patch.api_format !== undefined && patch.api_format !== draft.api_format)
    );
    if (endpointChanged) {
      setApiKeyInput("");
      clearModelTests();
    }
    setDraft(d => d ? {...d, ...patch, ...(endpointChanged ? {api_key: "", has_key: false, enabled: false} : {})} : d);
    scheduleSave();
  };

  const toggleApiKeyVisibility = async () => {
    if (showApiKey) {
      showApiKeyRef.current = false;
      setShowApiKey(false);
      return;
    }
    if (!draft?.has_key || (apiKeyInput && apiKeyInput !== API_KEY_MASK)) {
      showApiKeyRef.current = true;
      setShowApiKey(true);
      return;
    }
    setApiKeyRevealing(true);
    setApiKeyRevealError(null);
    try {
      const revealed = await api.revealProviderApiKey(draft.id);
      setApiKeyInput(revealed.api_key);
      showApiKeyRef.current = true;
      setShowApiKey(true);
    } catch (err) {
      setApiKeyRevealError(err instanceof Error ? err.message : "无法显示已保存的 API Key。");
    } finally {
      setApiKeyRevealing(false);
    }
  };

  const updateModels = (fn: (models: ProviderModel[]) => ProviderModel[]) => {
    setDraft((d) => (d ? { ...d, models: fn(d.models) } : d));
    clearModelTests();
    scheduleSave();
  };

  const updateModel = (index: number, patch: Partial<ProviderModel>) => {
    updateModels((models) =>
      models.map((m, i) => (i === index ? { ...m, ...patch } : m)),
    );
  };

  const openModelDialog = () => {
    if (!draft) return;
    const emptyIndex = draft.models.findIndex((m) => !m.name.trim());
    if (emptyIndex >= 0) {
      setEditingIndex(emptyIndex);
      return;
    }
    const next = defaultModel("");
    const index = draft.models.length;
    setDraft((d) => (d ? { ...d, models: [...d.models, next] } : d));
    clearModelTests();
    setEditingIndex(index);
  };

  const saveModel = (model: ProviderModel) => {
    const index = editingIndex;
    setEditingIndex(null);
    if (index === null) return;
    updateModels((models) => models.map((m, i) => (i === index ? normalizeModel(model) : m)));
  };

  const cancelModelEdit = () => {
    const index = editingIndex;
    const models = draft?.models ?? [];
    setEditingIndex(null);
    if (index === null) return;
    if (!models[index]?.name.trim()) {
      updateModels((list) => list.filter((_, i) => i !== index));
    }
  };

  const restoreDefault = () => {
    if (!draft?.preset_key) return;
    const preset = PROVIDER_PRESETS.find((p) => p.key === draft.preset_key);
    if (!preset) return;
    updateDraft({base_url: preset.base_url, api_format: "openai_chat"});
    setMenuOpen(false);
  };

  const activate = async (modelName?: string) => {
    if (!draft || !settings) return;
    if (!draft.enabled) {
      setActionError("提供商已停用，请先启用再设为当前使用");
      return;
    }
    const cleaned = cleanModels(draft.models);
    if (cleaned.length === 0) {
      setActionError("请先添加一个模型。");
      return;
    }
    const usable = cleaned.filter((m) => m.enabled ?? true);
    if (!usable.length) {
      setActionError("请先启用至少一个模型");
      return;
    }
    const pool = usable;
    const keepActive =
      settings.active.provider_id === draft.id &&
      pool.some((m) => m.name === settings.active.model);
    const target =
      (modelName ? pool.find((m) => m.name === modelName) :
        keepActive ? pool.find((m) => m.name === settings.active.model) : pool[0]);
    if (!target) return;
    const variant =
      (keepActive && target.name === settings.active.model ? settings.active.reasoning_variant : undefined) ?? modelVariant(target);
    if (!await flushSave()) return;
    setActionError(null);
    setSaveState("saving");
    try {
      const {settings: updated} = await api.setDefaultModel({
        provider_id: draft.id, model: target.name, reasoning_variant: variant,
      });
      saveQueueRef.current = Promise.resolve({settings: updated});
      settingsRef.current = updated;
      setSettings(updated);
      flashSaved();
      setMenuOpen(false);
    } catch (err) {
      setSaveState("idle");
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const toggleProviderEnabled = async (enabled: boolean) => {
    if (!draft || !settings || saveState === "saving") return;
    let active = settings.active;
    if (enabled) {
      if (!draft.base_url.trim() || !(apiKeyInput.trim() || draft.has_key)) {
        setActionError("请先填写接口地址和 API Key。");
        return;
      }
      const model = cleanModels(draft.models).find(item => item.enabled !== false);
      if (!model) {
        setActionError("请先添加并启用至少一个模型。");
        return;
      }
      const hasDefault = settings.providers.some(provider => provider.id === active.provider_id &&
        provider.enabled !== false && provider.models.some(item => item.name === active.model && item.enabled !== false));
      if (!hasDefault) {
        active = {provider_id: draft.id, model: model.name, reasoning_variant: modelVariant(model)};
      }
    } else if (active.provider_id === draft.id) {
      const fallback = settings.providers.find(
        provider => provider.id !== draft.id && provider.enabled !== false &&
          provider.models.some(model => model.enabled !== false),
      );
      active = fallback ? activeForProvider(fallback) : {provider_id: "", model: ""};
    }
    const nextDraft = {...draft, enabled};
    setDraft(nextDraft);
    if (!await saveDraft({active, draftOverride: nextDraft})) {
      setDraft(current => current?.id === draft.id && current.enabled === enabled
        ? {...current, enabled: draft.enabled} : current);
    }
  };

  const deleteProvider = async () => {
    if (!draft || draft.kind !== "custom" || !settings) return;
    if (!window.confirm(`删除提供商「${draft.name || "未命名"}」？此操作不可撤销。`)) return;
    setMenuOpen(false);
    if (saveTimerRef.current) {
      clearTimeout(saveTimerRef.current);
      saveTimerRef.current = null;
    }
    setActionError(null);
    setSaveState("saving");
    try {
      const providers = settings.providers.filter((p) => p.id !== draft.id);
      let active = settings.active;
      if (active.provider_id === draft.id) {
        const next = providers.find((p) => (p.enabled ?? true) && p.models.some(m => m.enabled !== false));
        active = next ? activeForProvider(next) : { provider_id: "", model: "" };
      }
      const previous = await saveQueueRef.current;
      await api.saveSettings({providers, active, expected_revision: previous?.settings.revision ?? settings.revision});
      setSelectedId(null);
      setDraft(null);
      setApiKeyInput("");
      clearEditorState();
      await load();
      flashSaved();
    } catch (err) {
      setSaveState("idle");
      setSettingsConflict(err instanceof ApiError && err.status === 409);
      setActionError(err instanceof Error ? err.message : String(err));
    }
  };

  const runModelTest = async (index: number, model: ProviderModel) => {
    if (!draft) return;
    if (!draft.base_url.trim()) {
      setModelTests((s) => ({ ...s, [index]: { status: "error", message: "请先填写 Base URL" } }));
      return;
    }
    modelTestRequests.current.get(index)?.abort();
    const controller = new AbortController();
    modelTestRequests.current.set(index, controller);
    setModelTests((s) => ({ ...s, [index]: { status: "pending" } }));
    try {
      const res = await api.testConnection({
        base_url: draft.base_url.trim(),
        api_key: apiKeyInput,
        api_format: draft.api_format,
        model: model.name,
        provider_id: draft.id,
      }, controller.signal);
      if (controller.signal.aborted) return;
      setModelTests((s) => ({
        ...s,
        [index]: {
          status: "ok",
          latency_ms: res.latency_ms,
          family: res.profile?.display_name || res.profile?.family,
          cached: res.cached,
        },
      }));
    } catch (err) {
      if (controller.signal.aborted) return;
      setModelTests((s) => ({
        ...s,
        [index]: { status: "error", message: err instanceof Error ? err.message : String(err) },
      }));
    } finally {
      if (modelTestRequests.current.get(index) === controller) modelTestRequests.current.delete(index);
    }
  };

  if (loadError) {
    return (
      <div className="h-full px-6 py-8">
        <div className="mx-auto flex max-w-4xl items-start gap-2 rounded-xl border border-red-300/50 bg-red-500/10 px-4 py-3 text-sm text-danger">
          加载设置失败：{loadError}
        </div>
      </div>
    );
  }

  if (!settings) {
    return (
      <div className="flex h-full items-center justify-center">
        <Loader2 className="h-6 w-6 animate-spin opacity-50" />
      </div>
    );
  }

  const filter = query.trim().toLowerCase();
  const filtered = settings.providers.filter(provider => provider.name.toLowerCase().includes(filter));
  const activeProvider = settings.providers.find(provider => provider.id === settings.active.provider_id);
  const isActive = (id: string) => settings.active.provider_id === id;

  return (
    <div className="settings-content">
      <div className="providers-shell">
        <header className="mb-5 flex flex-wrap items-center justify-between gap-4">
          <div className="min-w-0">
            <h2 className="settings-title">模型提供商</h2>
            <p className="mt-1 break-words text-sm opacity-75">
              {activeProvider ? `默认模型 · ${activeProvider.name} / ${settings.active.model}` : "AI 尚未启用"}
            </p>
          </div>
          <button type="button" onClick={() => void openAdd()} aria-expanded={adding}
            className="inline-flex min-h-10 items-center gap-2 rounded-xl bg-brand px-4 text-sm font-medium text-white transition-colors hover:bg-brand-dark">
            <Plus size={16} aria-hidden="true"/>添加提供商
          </button>
        </header>

        <div className="provider-layout">
          <aside aria-label="切换提供商" className="provider-rail min-w-0">
            <div className="provider-rail-heading">
              <h2 className="text-sm font-semibold">提供商</h2>
              <span className="ml-2 text-xs tabular-nums text-secondary">{settings.providers.length}</span>
            </div>
            {settings.providers.length > 6 && <div className="relative mx-3 mt-3">
              <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 opacity-50" aria-hidden="true"/>
              <input value={query} onChange={event => setQuery(event.target.value)}
                aria-label="搜索提供商" placeholder="搜索提供商"
                className="w-full rounded-lg border bg-[var(--surface-card)] py-2 pl-9 pr-3 text-sm"/>
            </div>}
            <div className="provider-list grid gap-1 p-3">
              {filtered.length === 0 && (
                <p className="px-1 py-2 text-xs opacity-40">
                  {settings.providers.length === 0 ? "还没有提供商" : "没有匹配的提供商"}
                </p>
              )}
              {filtered.map((p) => {
                const selected = !adding && p.id === selectedId;
                return (
                  <button
                    key={p.id}
                    aria-pressed={selected}
                    title={p.name}
                    onClick={() => void selectProvider(p.id)}
                    className={clsx(
                      "provider-item inline-flex min-h-10 min-w-0 items-center gap-1.5 rounded-lg border px-2 text-left transition-colors",
                      selected ? "border-brand/40 bg-brand/10 text-[var(--link)]" : "border-transparent hover:bg-[var(--muted)]",
                    )}
                  >
                    <Cable size={15} className="shrink-0 opacity-65" aria-hidden="true"/>
                    <span className="min-w-0 flex-1 truncate text-sm font-medium">{p.name}</span>
                    {p.enabled !== false && isActive(p.id) && (
                      <span className="shrink-0 rounded bg-[var(--accent-soft)] px-1.5 py-0.5 text-[11px] font-medium text-[var(--link)]">
                        使用中
                      </span>
                    )}
                    {p.enabled === false && (
                      <span
                        className="shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium text-secondary"
                        style={{ background: "var(--muted)" }}
                      >
                        已停用
                      </span>
                    )}
                    {p.enabled !== false && !isActive(p.id) && (
                      <span className="shrink-0 rounded bg-emerald-500/12 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-400">
                        已启用
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </aside>

          <div className="provider-editor min-w-0">
            {adding ? (
              <section className="panel-enter">
                <header><h2 className="text-lg font-semibold">添加提供商</h2></header>
                <div className="provider-presets">
                <p className="mb-4 text-xs opacity-60">从预设中选择，或创建自定义提供商。</p>
                <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,12rem),1fr))] gap-2">
                  {PROVIDER_PRESETS.map((p) => (
                    <button
                      key={p.key}
                      onClick={() => createProvider(p.key)}
                      className="min-w-0 rounded-xl border px-3 py-2.5 text-left transition-colors hover:bg-[var(--muted)]"
                      style={{ borderColor: "var(--border)" }}
                    >
                      <span className="block text-sm font-medium">{p.name}</span>
                      <span className="mt-0.5 block truncate text-[11px] opacity-50">{p.base_url}</span>
                    </button>
                  ))}
                  <button
                    onClick={() => createProvider("custom")}
                    className="min-w-0 rounded-xl border px-3 py-2.5 text-left transition-colors hover:bg-[var(--muted)]"
                    style={{ borderColor: "var(--border)" }}
                  >
                    <span className="block text-sm font-medium">自定义</span>
                    <span className="mt-0.5 block truncate text-[11px] opacity-50">任意 OpenAI / Anthropic 兼容端点</span>
                  </button>
                </div>
                <div className="mt-4 flex gap-2 border-t pt-4" style={{ borderColor: "var(--border)" }}>
                  <button
                    onClick={() => {
                      setAdding(false);
                      setActionError(null);
                    }}
                    className="rounded-lg border px-3 py-1.5 text-xs hover:bg-[var(--muted)]"
                    style={{ borderColor: "var(--border)" }}
                  >
                    取消
                  </button>
                </div>
                </div>
              </section>
            ) : draft ? (
              <section aria-labelledby="provider-name" className="min-w-0">
                <header className="flex-wrap gap-3">
                  <div className="flex min-w-0 flex-1 basis-48 items-center gap-3">
                    <span className="grid size-10 shrink-0 place-items-center rounded-xl bg-brand/10 text-[var(--link)]">
                      <Cable size={19} aria-hidden="true"/>
                    </span>
                    <div className="provider-identity flex min-w-0 items-center gap-x-2">
                      <h2 id="provider-name" className="truncate text-lg font-semibold" title={draft.name}>{draft.name || "未命名提供商"}</h2>
                      <FormatBadge format={draft.api_format}/>
                    </div>
                  </div>

                  {saveState !== "idle" && (
                    <span role="status" className="text-xs opacity-70">
                      {saveState === "saving" ? "保存中…" : "已保存"}
                    </span>
                  )}
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="flex items-center gap-1.5 text-xs">
                      <span aria-hidden="true" className={clsx("size-1.5 rounded-full", draft.enabled ? "bg-emerald-500" : "bg-[var(--foreground)]/35")}/>
                      {draft.enabled ? "已启用" : "已停用"}
                    </span>
                    <EnableSwitch
                      checked={draft.enabled}
                      onChange={enabled => void toggleProviderEnabled(enabled)}
                      disabled={saveState === "saving"}
                      label={draft.enabled ? "停用提供商" : "启用提供商"}
                      title="启用或停用提供商"
                    />
                    <div className="relative">
                      <button
                        onClick={() => setMenuOpen((o) => !o)}
                        title="更多操作"
                        aria-label="更多操作"
                        aria-expanded={menuOpen}
                        className="flex h-7 w-7 items-center justify-center rounded-lg opacity-60 transition-colors hover:bg-[var(--muted)] hover:opacity-100"
                      >
                        <MoreHorizontal className="h-4 w-4" />
                      </button>
                      {menuOpen && (
                        <>
                          <div className="fixed inset-0 z-30" onClick={() => setMenuOpen(false)} />
                          <div
                            className="absolute right-0 top-8 z-40 w-40 overflow-hidden rounded-xl border py-1 shadow-lg"
                            style={{ borderColor: "var(--border)", background: "var(--background)" }}
                          >
                            <button
                              onClick={() => void activate()}
                              className={clsx(
                                "flex w-full items-center justify-between px-3 py-1.5 text-left text-xs hover:bg-[var(--muted)]",
                                isActive(draft.id) && "text-brand",
                              )}
                            >
                              设为当前使用
                              {isActive(draft.id) && <Check className="h-3.5 w-3.5" />}
                            </button>
                            {draft.kind === "preset" && (
                              <button
                                onClick={restoreDefault}
                                className="flex w-full items-center gap-1.5 px-3 py-1.5 text-left text-xs hover:bg-[var(--muted)]"
                              >
                                <Undo2 className="h-3.5 w-3.5" />
                                恢复默认接口
                              </button>
                            )}
                            {draft.kind === "custom" && (
                              <button
                                onClick={() => void deleteProvider()}
                                className="flex w-full items-center px-3 py-1.5 text-left text-xs text-danger hover:bg-red-500/10"
                              >
                                删除
                              </button>
                            )}
                          </div>
                        </>
                      )}
                    </div>
                  </div>
                </header>

                {actionError && (
                  <p role="alert" className="mb-4 break-words rounded-xl border border-red-300/50 bg-red-500/10 px-3 py-2 text-sm text-danger">
                    {actionError}
                  </p>
                )}
                {settingsConflict && <button type="button" className="mb-4 text-sm underline"
                  onClick={() => void load(undefined, true)}>读取最新配置，保留当前编辑</button>}
                <div className="provider-detail-grid">
                  <section aria-labelledby="provider-connection" className="min-w-0">
                    <h3 id="provider-connection" className="mb-3 flex min-h-9 items-center gap-2 text-base font-semibold">
                      <SlidersHorizontal className="size-4 text-[var(--link)]" aria-hidden="true"/>连接设置
                    </h3>
                    <div className="provider-fields">
                      <Field label="名称">
                        <input
                          value={draft.name}
                          onChange={(e) => updateDraft({ name: e.target.value })}
                          className="w-full rounded-lg border bg-transparent px-3 py-2 text-sm outline-none focus:border-brand-light"
                        />
                      </Field>
                      <Field label="Base URL">
                        <input
                          value={draft.base_url}
                          onChange={(e) => updateDraft({ base_url: e.target.value })}
                          placeholder="https://api.example.com/v1"
                          className="w-full rounded-lg border bg-transparent px-3 py-2 text-sm outline-none focus:border-brand-light"
                        />
                      </Field>
                      <Field label="API Key">
                        <div className="relative">
                          <input
                            type={showApiKey ? "text" : "password"}
                            value={apiKeyInput}
                            onChange={(e) => {
                              setApiKeyInput(e.target.value);
                              clearModelTests();
                              scheduleSave();
                            }}
                            placeholder="粘贴你的 API Key"
                            autoComplete="off"
                            aria-label="API Key"
                            className="w-full rounded-lg border bg-transparent px-3 py-2 pr-9 text-sm outline-none focus:border-brand-light"
                            style={{ borderColor: "var(--border)" }}
                          />
                          <button
                            type="button"
                            onClick={() => void toggleApiKeyVisibility()}
                            title={apiKeyRevealing ? "读取密钥中" : showApiKey ? "隐藏密钥" : "显示密钥"}
                            aria-label={apiKeyRevealing ? "读取密钥中" : showApiKey ? "隐藏密钥" : "显示密钥"}
                            disabled={apiKeyRevealing}
                            className="absolute right-1.5 top-1/2 flex h-7 w-7 -translate-y-1/2 items-center justify-center rounded-md opacity-50 transition-colors hover:bg-[var(--muted)] hover:opacity-100 disabled:cursor-wait disabled:opacity-40"
                          >
                            {apiKeyRevealing ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> :
                              showApiKey ? <EyeOff className="h-3.5 w-3.5" /> : <Eye className="h-3.5 w-3.5" />}
                          </button>
                        </div>
                        <p className="mt-1.5 text-[11px] text-secondary">
                          {draft.has_key ? "已保存到本机，默认隐藏。点击眼睛显示，直到再次点击隐藏或切换提供商。" : "尚未保存 API Key。"}
                        </p>
                        {apiKeyRevealError && (
                          <p role="status" className="mt-1 text-[11px] text-danger">{apiKeyRevealError}</p>
                        )}
                      </Field>
                      <Field label="API 格式">
                        <select
                          value={draft.api_format}
                          title={API_FORMAT_LABEL[draft.api_format]}
                          onChange={(e) => updateDraft({ api_format: e.target.value as ApiFormat })}
                          className="w-full rounded-lg border bg-transparent px-3 py-2 text-sm outline-none focus:border-brand-light"
                          style={{ borderColor: "var(--border)" }}
                        >
                          {(Object.keys(API_FORMAT_LABEL) as ApiFormat[]).map((f) => (
                            <option key={f} value={f}>
                              {API_FORMAT_LABEL[f]}
                            </option>
                          ))}
                        </select>
                      </Field>
                    </div>
                  </section>

                  <section aria-labelledby="provider-models" className="flex min-w-0 flex-col gap-3">
                    <ModelCatalog key={draft.id} onAdd={openModelDialog}
                      connection={{base_url: draft.base_url, api_format: draft.api_format, provider_id: draft.id, api_key: apiKeyInput}}
                      existing={draft.models.map(model => model.name.trim())}
                      onImport={choices => updateModels(models => [
                        ...models,
                        ...choices.filter(item => !models.some(model => model.name.trim() === item.id))
                          .map(item => ({...defaultModel(item.id), display_name: item.display_name})),
                      ])}/>
                    {draft.models.length === 0 && (
                      <div className="grid justify-items-center gap-2 rounded-xl border border-dashed bg-[var(--surface-subtle)] px-3 py-6 text-center">
                        <span className="grid size-8 place-items-center rounded-lg bg-brand/10 text-[var(--link)]">
                          <Layers3 size={17} aria-hidden="true"/>
                        </span>
                        <p className="text-sm font-medium">还没有模型</p>
                        <p className="text-xs opacity-70">拉取上游列表，或手动添加模型 ID。</p>
                      </div>
                    )}
                    {draft.models.map((m, i) => {
                      const state = modelTests[i];
                      const isDefault = isActive(draft.id) && settings.active.model === m.name;
                      const variant = m.reasoning?.enabled ? m.reasoning.default_variant : null;
                      return (
                        <div
                          key={i}
                          className={clsx(
                            "rounded-xl border px-3 py-2",
                            m.enabled === false && "opacity-50",
                          )}
                          style={{ borderColor: "var(--border)" }}
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <div className="min-w-0 flex-1 basis-44">
                              <div className="flex items-center gap-1.5">
                                <span className="truncate text-sm font-medium" title={m.display_name || m.name}>
                                  {m.display_name || m.name || "未命名模型"}
                                </span>
                                {m.display_name && m.display_name !== m.name && (
                                  <span className="truncate text-[11px] text-secondary" title={m.name}>{m.name}</span>
                                )}
                              </div>
                              <div className="mt-1 flex flex-wrap items-center gap-1">
                                {m.context_window != null && m.context_window > 0 && (
                                  <ModelBadge title={`上下文长度 ${m.context_window} tokens`}>
                                    {formatContextWindow(m.context_window)}
                                  </ModelBadge>
                                )}
                                {m.modalities != null && (
                                  <ModelBadge
                                    title={
                                      m.modalities.image
                                        ? "视觉能力：显式声明支持图片输入"
                                        : "视觉能力：显式声明不支持图片输入"
                                    }
                                  >
                                    {m.modalities.image ? "视觉" : "无视觉"}
                                  </ModelBadge>
                                )}
                                {variant ? (
                                  <ModelBadge
                                    testId="model-variant-badge"
                                    title={`思考档位：${variant}（可选档位 ${m.reasoning?.variants.join(" / ") || "无"}）`}
                                  >
                                    {variant}
                                  </ModelBadge>
                                ) : (
                                  m.reasoning?.enabled && <ModelBadge title="推理已启用，未设默认档位">思考</ModelBadge>
                                )}
                                {isDefault && <ModelBadge>默认模型</ModelBadge>}
                                {m.enabled === false && <ModelBadge>已停用</ModelBadge>}
                              </div>
                            </div>
                            <div className="ml-auto flex max-w-full shrink-0 flex-wrap items-center justify-end gap-0.5">
                              {draft.enabled && m.enabled !== false && m.name.trim() && !isDefault && (
                                <button type="button" onClick={() => void activate(m.name.trim())} disabled={saveState === "saving"}
                                  aria-label={`设为默认模型 ${m.name}`}
                                  className="min-h-8 rounded-lg px-2 text-xs text-[var(--link)] hover:bg-[var(--muted)] disabled:opacity-50">
                                  设为默认
                                </button>
                              )}
                              <button
                                onClick={() => void runModelTest(i, m)}
                                disabled={!m.name.trim()}
                                title={`测试 ${m.name || "未命名模型"}`}
                                aria-label={`测试 ${m.name || "未命名模型"}`}
                                className="flex h-8 w-8 items-center justify-center rounded-lg opacity-60 transition-colors hover:bg-[var(--muted)] hover:opacity-100 disabled:cursor-not-allowed disabled:opacity-30"
                              >
                                {state?.status === "pending" ? (
                                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                                ) : (
                                  <Zap className="h-3.5 w-3.5" />
                                )}
                              </button>
                              <button
                                onClick={() => setEditingIndex(i)}
                                title={`编辑 ${m.name || "未命名模型"}`}
                                aria-label={`编辑 ${m.name || "未命名模型"}`}
                                className="flex h-8 w-8 items-center justify-center rounded-lg opacity-60 transition-colors hover:bg-[var(--muted)] hover:opacity-100"
                              >
                                <Pencil className="h-3.5 w-3.5" />
                              </button>
                              <button
                                onClick={() => updateModels((models) => models.filter((_, idx) => idx !== i))}
                                title={`删除 ${m.name || "未命名模型"}`}
                                aria-label={`删除 ${m.name || "未命名模型"}`}
                                className="flex h-8 w-8 items-center justify-center rounded-lg text-danger transition-colors hover:bg-red-500/10"
                              >
                                <Trash2 className="h-3.5 w-3.5" />
                              </button>
                              <EnableSwitch
                                checked={m.enabled ?? true}
                                onChange={(next) => updateModel(i, { enabled: next })}
                                label={m.enabled ? `停用模型 ${m.name}` : `启用模型 ${m.name}`}
                                title={`启用或停用模型 ${m.name || "未命名模型"}`}
                              />
                            </div>
                          </div>
                          {state && state.status !== "pending" && (
                            <p
                              className={clsx(
                                "mt-1 break-all text-[11px]",
                                state.status === "ok"
                                  ? "text-emerald-600 dark:text-emerald-400"
                                  : "text-danger",
                              )}
                            >
                              {state.status === "ok"
                                ? `连接成功 · ${state.latency_ms} ms${state.family ? ` · ${state.family}` : ""}${state.cached ? " · 已缓存" : ""}`
                                : state.message}
                            </p>
                          )}
                        </div>
                      );
                    })}
                  </section>

                </div>
              </section>
            ) : (
              <div className="flex flex-col items-center justify-center px-6 py-16 text-center">
                <Cable className="mb-3 h-8 w-8 opacity-30" />
                <p className="text-sm opacity-60">选择一个提供商进行编辑</p>
                <p className="mt-1 text-xs opacity-40">或点击「添加提供商」接入新的模型服务</p>
              </div>
            )}
          </div>
        </div>
      </div>

      {editingIndex !== null && draft && (
        <ModelEditDialog
          title={draft.models[editingIndex]?.name ? "编辑模型" : "添加模型"}
          initial={draft.models[editingIndex] ?? defaultModel("")}
          onSave={saveModel}
          onCancel={cancelModelEdit}
        />
      )}
    </div>
  );
}

function Field({ label, hint, children }: { label: string; hint?: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col gap-1.5">
      <label className="flex flex-col gap-1.5">
        <span className="text-xs font-medium opacity-70">{label}</span>
        {children}
      </label>
      {hint && <p className="text-[11px] opacity-50">{hint}</p>}
    </div>
  );
}
