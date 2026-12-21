"use client";

import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { AppSettings } from "@/lib/types";

type FeatureState = NonNullable<AppSettings["features"]>;

const defaults: FeatureState = {
  project_command_execution: false,
  web_container_runtime: false,
  max_project_runtime_seconds: 300,
  max_project_output_bytes: 20000,
  max_active_project_processes: 1,
};

export function FeaturesView() {
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [features, setFeatures] = useState<FeatureState>(defaults);
  const [saving, setSaving] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    api.getSettings().then(value => {
      setSettings(value);
      setFeatures({...defaults, ...(value.features ?? {})});
    }).catch(() => setMessage("功能设置读取失败。"));
  }, []);

  async function save(next: FeatureState) {
    if (!settings) return;
    setFeatures(next);
    setSaving(true);
    setMessage("");
    try {
      const result = await api.saveSettings({
        providers: settings.providers,
        active: settings.active,
        features: next,
        expected_revision: settings.revision,
      });
      setSettings(result.settings);
      setFeatures({...defaults, ...(result.settings.features ?? next)});
      setMessage("已保存");
    } catch (error) {
      setMessage(error instanceof Error ? error.message : "保存失败。");
    } finally {
      setSaving(false);
    }
  }

  const toggle = (key: "project_command_execution" | "web_container_runtime") =>
    void save({...features, [key]: !features[key]});

  return (
    <div className="settings-content max-w-3xl" data-testid="settings-features-view">
      <div className="mb-6">
        <h1 className="settings-title">实验功能</h1>
        <p className="mt-2 text-sm leading-6 text-secondary">
          这些能力会启动本地进程或占用额外资源，默认关闭。开启后只对新启动的课程项目生效。
        </p>
      </div>

      <section className="space-y-3">
        <FeatureToggle
          title="允许课程项目执行命令"
          description="允许项目在受控工作区内执行预置命令，用于构建、检查和运行课程项目。"
          checked={features.project_command_execution}
          disabled={!settings || saving}
          onChange={() => toggle("project_command_execution")}
        />
        <FeatureToggle
          title="允许 Web 容器运行"
          description="允许课程项目启动本地 Web 服务并绑定回环地址，适合 Web 实验课程。"
          checked={features.web_container_runtime}
          disabled={!settings || saving}
          onChange={() => toggle("web_container_runtime")}
        />
      </section>

      <section className="mt-8 rounded-2xl border bg-[var(--surface-card)] p-4">
        <h2 className="text-sm font-semibold">资源上限</h2>
        <p className="mt-1 text-sm text-secondary">用于限制本地项目运行的时间、输出和并发数量。</p>
        <div className="mt-4 grid gap-4 sm:grid-cols-3">
          <NumberField label="最长运行时间（秒）" value={features.max_project_runtime_seconds}
            min={30} max={3600} disabled={!settings || saving}
            onChange={value => setFeatures(current => ({...current, max_project_runtime_seconds: value}))}
            onBlur={() => void save(features)} />
          <NumberField label="最大输出（字节）" value={features.max_project_output_bytes}
            min={1024} max={200000} disabled={!settings || saving}
            onChange={value => setFeatures(current => ({...current, max_project_output_bytes: value}))}
            onBlur={() => void save(features)} />
          <NumberField label="最大并发进程" value={features.max_active_project_processes}
            min={1} max={8} disabled={!settings || saving}
            onChange={value => setFeatures(current => ({...current, max_active_project_processes: value}))}
            onBlur={() => void save(features)} />
        </div>
      </section>
      {message && <p role="status" className="mt-4 text-sm text-secondary">{message}</p>}
    </div>
  );
}

function FeatureToggle({title, description, checked, disabled, onChange}: {
  title: string; description: string; checked: boolean; disabled: boolean; onChange: () => void;
}) {
  return (
    <button type="button" role="switch" aria-checked={checked} disabled={disabled} onClick={onChange}
      className="flex w-full items-center justify-between gap-4 rounded-2xl border bg-[var(--surface-card)] p-4 text-left transition-colors hover:border-brand/50 disabled:opacity-60">
      <span className="min-w-0">
        <strong className="block text-sm">{title}</strong>
        <span className="mt-1 block text-sm leading-6 text-secondary">{description}</span>
      </span>
      <span aria-hidden="true" className={`relative h-6 w-11 shrink-0 rounded-full transition-colors ${checked ? "bg-brand" : "bg-slate-300 dark:bg-slate-700"}`}>
        <span className={`absolute top-1 h-4 w-4 rounded-full bg-white shadow transition-transform ${checked ? "translate-x-6" : "translate-x-1"}`} />
      </span>
    </button>
  );
}

function NumberField({label, value, min, max, disabled, onChange, onBlur}: {
  label: string; value: number; min: number; max: number; disabled: boolean;
  onChange: (value: number) => void; onBlur: () => void;
}) {
  return (
    <label className="text-sm">
      <span className="block text-secondary">{label}</span>
      <input type="number" value={value} min={min} max={max} disabled={disabled}
        onChange={event => onChange(Number(event.target.value) || min)}
        onBlur={onBlur}
        className="mt-1 w-full rounded-lg border bg-[var(--surface-subtle)] px-3 py-2" />
    </label>
  );
}
