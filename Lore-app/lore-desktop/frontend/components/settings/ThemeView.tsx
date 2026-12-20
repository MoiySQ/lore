"use client";

import { useTheme } from "@/lib/theme";
import { useRuntime } from "../Runtime";
import clsx from "clsx";
import { Check, Laptop, Moon, Sparkles, Sun } from "lucide-react";

export function ThemeView() {
  const {palette, mode, applyPalette, applyMode, display, applyDisplay} = useTheme();
  const {shared} = useRuntime();

  return (
    <div className="settings-content theme-options max-w-4xl" data-testid="settings-theme-view">
      <div className="mb-6">
        <h1 className="settings-title">外观与主题</h1>
      </div>

      {/* 调色方案 */}
      <section className="mb-10">
        <div className="mb-4">
          <h2 className="text-sm font-semibold tracking-wide text-[var(--foreground)]">
            调色方案
          </h2>
          <p className="mt-1 text-sm leading-6 opacity-75">
            选择按钮、链接和页面背景的配色。
          </p>
        </div>

        <div className="grid grid-cols-[repeat(auto-fit,minmax(min(100%,16rem),1fr))] gap-4">
          {/* 科技蓝（默认） */}
          <button
            type="button"
            aria-pressed={palette === "blue"}
            onClick={() => applyPalette("blue")}
            className={clsx(
              "flex min-w-0 flex-col justify-between rounded-2xl border p-4 text-left transition-colors",
              palette === "blue"
                ? "border-brand bg-brand/[0.04] shadow-sm ring-2 ring-brand/20"
                : "border-[var(--border)] bg-[var(--surface-card)] hover:border-brand/50 hover:bg-[var(--muted)]",
            )}
          >
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className="h-3 w-3 shrink-0 rounded-full bg-[#245ecb]" />
                  <span className="text-sm font-medium">科技蓝（Oceanic Blue）</span>
                </div>
                <span className="rounded-full bg-brand/10 px-2 py-0.5 text-xs font-medium text-brand-dark dark:text-[var(--link)]">
                  默认
                </span>
              </div>
              <p className="mt-2 text-sm leading-6 opacity-75">
                蓝色强调，搭配浅灰或深蓝背景。
              </p>
            </div>

            {/* 色板预览胶囊 */}
            <div className="mt-4 flex items-center justify-between gap-2 border-t pt-3">
              <div className="flex min-w-0 items-center gap-1">
                <span className="h-5 w-5 rounded-md bg-[#245ecb] shadow-xs" title="主色 #245ecb" />
                <span className="h-5 w-5 rounded-md bg-[#3b82f6] shadow-xs" title="次亮色 #3b82f6" />
                <span className="h-5 w-5 rounded-md bg-[#1d4ed8] shadow-xs" title="深色 #1d4ed8" />
                <span className="h-5 w-5 rounded-md border border-slate-300 bg-[#f5f7fb] shadow-xs" title="浅色画布 #f5f7fb" />
                <span className="h-5 w-5 rounded-md border border-slate-700 bg-[#0b0f19] shadow-xs" title="暗色画布 #0b0f19" />
              </div>
              {palette === "blue" && (
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand text-white">
                  <Check className="h-3.5 w-3.5" />
                </span>
              )}
            </div>
          </button>

          {/* 经典墨绿（可选） */}
          <button
            type="button"
            aria-pressed={palette === "green"}
            onClick={() => applyPalette("green")}
            className={clsx(
              "flex min-w-0 flex-col justify-between rounded-2xl border p-4 text-left transition-colors",
              palette === "green"
                ? "border-brand bg-brand/[0.04] shadow-sm ring-2 ring-brand/20"
                : "border-[var(--border)] bg-[var(--surface-card)] hover:border-brand/50 hover:bg-[var(--muted)]",
            )}
          >
            <div>
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex items-center gap-2">
                  <span className={clsx("h-3 w-3 shrink-0 rounded-full", shared ? "bg-[#156551]" : "bg-[#1c5a40]")} />
                  <span className="text-sm font-medium">经典墨绿（Forest Green）</span>
                </div>
              </div>
              <p className="mt-2 text-sm leading-6 opacity-75">
                墨绿强调，搭配{shared ? "浅灰绿" : "米色"}或深绿背景。
              </p>
            </div>

            {/* 色板预览胶囊 */}
            <div className="mt-4 flex items-center justify-between gap-2 border-t pt-3">
              <div className="flex min-w-0 items-center gap-1">
                <span className={clsx("h-5 w-5 rounded-md shadow-xs", shared ? "bg-[#156551]" : "bg-[#1c5a40]")} title={shared ? "主色 #156551" : "主色 #1c5a40"} />
                <span className={clsx("h-5 w-5 rounded-md shadow-xs", shared ? "bg-[#1d7e63]" : "bg-[#2d7a58]")} title={shared ? "次亮色 #1d7e63" : "次亮色 #2d7a58"} />
                <span className="h-5 w-5 rounded-md bg-[#143f2d] shadow-xs" title="深色 #143f2d" />
                <span className={clsx("h-5 w-5 rounded-md border shadow-xs", shared ? "bg-[#f4f8f6]" : "bg-[#f7f3ea]")} title={shared ? "浅色画布 #f4f8f6" : "纸张画布 #f7f3ea"} />
                <span className="h-5 w-5 rounded-md border border-[#2c3530] bg-[#161b18] shadow-xs" title="暗夜竹青 #161b18" />
              </div>
              {palette === "green" && (
                <span className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand text-white">
                  <Check className="h-3.5 w-3.5" />
                </span>
              )}
            </div>
          </button>
        </div>
      </section>

      {/* 色彩模式 */}
      <section className="mb-10">
        <div className="mb-4">
          <h2 className="text-sm font-semibold tracking-wide text-[var(--foreground)]">
            显示模式
          </h2>
          <p className="mt-1 text-sm leading-6 opacity-75">
            选择浅色、暗夜模式，或跟随系统自动切换。
          </p>
        </div>

        <div className="theme-modes grid grid-cols-3 gap-3.5">
          {/* 浅色 */}
          <button
            type="button"
            aria-pressed={mode === "light"}
            onClick={() => applyMode("light")}
            className={clsx(
              "flex flex-col items-center gap-2.5 rounded-2xl border p-4 text-center transition-colors",
              mode === "light"
                ? "border-brand bg-brand/[0.04] shadow-sm ring-2 ring-brand/20"
                : "border-[var(--border)] hover:bg-[var(--muted)]",
            )}
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-amber-500/10 text-amber-600 dark:text-amber-400">
              <Sun className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-medium text-[var(--foreground)]">浅色模式</div>
              <div className="mt-0.5 text-xs opacity-75">清晰明亮</div>
            </div>
          </button>

          {/* 暗夜 */}
          <button
            type="button"
            aria-pressed={mode === "dark"}
            onClick={() => applyMode("dark")}
            className={clsx(
              "flex flex-col items-center gap-2.5 rounded-2xl border p-4 text-center transition-colors",
              mode === "dark"
                ? "border-brand bg-brand/[0.04] shadow-sm ring-2 ring-brand/20"
                : "border-[var(--border)] hover:bg-[var(--muted)]",
            )}
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-indigo-500/10 text-indigo-500 dark:text-indigo-400">
              <Moon className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-medium text-[var(--foreground)]">暗夜模式</div>
              <div className="mt-0.5 text-xs opacity-75">适合暗光环境</div>
            </div>
          </button>

          {/* 跟随系统 */}
          <button
            type="button"
            aria-pressed={mode === "system"}
            onClick={() => applyMode("system")}
            className={clsx(
              "flex flex-col items-center gap-2.5 rounded-2xl border p-4 text-center transition-colors",
              mode === "system"
                ? "border-brand bg-brand/[0.04] shadow-sm ring-2 ring-brand/20"
                : "border-[var(--border)] hover:bg-[var(--muted)]",
            )}
          >
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-[var(--muted)]">
              <Laptop className="h-5 w-5" />
            </div>
            <div>
              <div className="text-sm font-medium text-[var(--foreground)]">跟随系统</div>
              <div className="mt-0.5 text-xs opacity-75">自动切换明暗</div>
            </div>
          </button>
        </div>
      </section>

      <section className="mb-10">
        <h2 className="text-sm font-semibold">学习界面</h2>
        <div className="display-preferences mt-4">
          <div>
            <div><strong>阅读字号</strong><p>调整课件正文和随堂练习的文字大小。</p></div>
            <div role="group" aria-label="阅读字号">
              {([["small", "小"], ["normal", "标准"], ["large", "大"]] as const).map(([value, label]) =>
                <button key={value} aria-pressed={display.readingSize === value} onClick={() => applyDisplay({readingSize: value})}>{label}</button>)}
            </div>
          </div>
          <div>
            <div><strong>正文宽度</strong><p>在宽屏上为代码与表格留出更多空间。</p></div>
            <div role="group" aria-label="正文宽度">
              {([["normal", "标准"], ["wide", "宽屏"]] as const).map(([value, label]) =>
                <button key={value} aria-pressed={display.readingWidth === value} onClick={() => applyDisplay({readingWidth: value})}>{label}</button>)}
            </div>
          </div>
          <div>
            <div><strong>界面密度</strong><p>调整课程列表与目录的行间距。</p></div>
            <div role="group" aria-label="界面密度">
              {([["comfortable", "舒适"], ["compact", "紧凑"]] as const).map(([value, label]) =>
                <button key={value} aria-pressed={display.density === value} onClick={() => applyDisplay({density: value})}>{label}</button>)}
            </div>
          </div>
        </div>
        <div className="reading-preference-preview mt-3 rounded-xl border bg-[var(--surface-card)] p-4">
          <span className="text-xs text-secondary">阅读预览</span>
          <h3 className="my-2 font-semibold">理解一个新概念</h3>
          <p>先观察一个具体的例子，再试着用自己的语言解释它。</p>
        </div>
      </section>

      {/* 实时效果预览卡片 */}
      <section>
        <div className="mb-4">
          <h2 className="text-sm font-semibold tracking-wide text-[var(--foreground)]">
            效果预览
          </h2>
        </div>

        <div aria-hidden="true" className="overflow-hidden rounded-2xl border border-[var(--border)] bg-[var(--surface-card)] shadow-md">
          {/* 模拟顶栏 */}
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[var(--border)] bg-[var(--surface-subtle)] px-4 py-2.5">
            <div className="flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-red-400/80" />
              <span className="h-2.5 w-2.5 rounded-full bg-amber-400/80" />
              <span className="h-2.5 w-2.5 rounded-full bg-emerald-400/80" />
              <span className="ml-2 text-xs opacity-75">Lore</span>
            </div>
            <div className="flex items-center gap-2">
              <span className="rounded-full bg-brand/10 px-2 py-0.5 text-xs font-medium text-brand-dark dark:text-[var(--link)]">
                {palette === "blue" ? "科技蓝" : "经典墨绿"} · {{light: "浅色", dark: "暗夜", system: "跟随系统"}[mode]}
              </span>
            </div>
          </div>

          {/* 模拟界面主体 */}
          <div className="theme-preview-body grid grid-cols-[140px_minmax(0,1fr)] p-4 text-xs">
            {/* 模拟侧栏 */}
            <div className="theme-preview-nav flex flex-col gap-1.5 border-r pr-3">
              {shared && <div className="rounded-lg px-2 py-1.5 opacity-75">首页</div>}
              <div className="rounded-lg px-2 py-1.5 opacity-75">
                我的课程
              </div>
              <div className="rounded-lg px-2 py-1.5 opacity-75">AI 开课</div>
              <div className="rounded-lg px-2 py-1.5 opacity-75">
                概念本
              </div>
              <div className="flex items-center gap-1.5 rounded-lg bg-brand/10 px-2 py-1.5 font-medium text-[var(--link)]">
                <Sparkles className="h-3 w-3" />
                <span>新对话</span>
              </div>
            </div>

            {/* 模拟对话区 */}
            <div className="theme-preview-chat flex flex-col gap-3 pl-4">
              {/* 助手消息 */}
              <div className="flex items-start gap-2">
                <div className="flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-brand text-white">
                  <Sparkles className="h-2.5 w-2.5" />
                </div>
                <div className="rounded-xl border bg-[var(--surface-subtle)] p-2.5 text-[var(--foreground)]">
                  你好！今天我们来学习异步事件架构与错误隔离机制。
                </div>
              </div>

              {/* 用户消息 */}
              <div className="flex items-start justify-end gap-2">
                <div className="rounded-xl bg-brand px-3 py-2 text-white shadow-xs">
                  好的，请先帮我拆解一下核心数据流！
                </div>
              </div>

              {/* 模拟操作按钮 */}
              <div className="mt-1 flex flex-wrap items-center gap-2">
                <span className="rounded-lg bg-brand px-2.5 py-1 font-medium text-white shadow-xs">
                  继续下一步
                </span>
                <span className="rounded-lg border bg-[var(--surface-card)] px-2.5 py-1">
                  记入概念本
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}
