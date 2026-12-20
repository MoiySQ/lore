"use client";

import { cva, type VariantProps } from "class-variance-authority";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import { Loader2, AlertCircle, CodeXml, Landmark, Languages, Orbit, ChartNoAxesCombined, Shapes } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import Link from "next/link";

export function cn(...values: ClassValue[]) {
  return twMerge(clsx(values));
}

const subjects = [
  {pattern: /数据|统计|分析|经济|商业|理财/, icon: ChartNoAxesCombined, color: "mint"},
  {pattern: /语言|英语|语文|日语|口语|法语|写作/, icon: Languages, color: "apricot"},
  {pattern: /代码|编程|python|java|前端|计算机|网络|开发/i, icon: CodeXml, color: "sky"},
  {pattern: /历史|艺术|社会|哲学|建筑/, icon: Landmark, color: "lilac"},
  {pattern: /科学|物理|天文|化学|生物/, icon: Orbit, color: "sky"},
];

export function CourseCover({course}: {course: {name: string}}) {
  const {icon: Icon, color} = subjects.find(item => item.pattern.test(course.name)) ?? {icon: Shapes, color: "lilac"};
  return <span className="course-cover" data-color={color} aria-hidden="true"><Icon strokeWidth={1.7}/></span>;
}

const action = cva("desk-action inline-flex min-h-10 items-center justify-center gap-2 rounded-xl px-4 py-2 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-4 disabled:cursor-not-allowed disabled:opacity-60", {
  variants: {tone: {
    primary: "bg-brand text-white hover:brightness-95 active:brightness-90 disabled:filter-none",
    subtle: "border border-[var(--border)] bg-[var(--surface-card)] [&:not(:disabled):hover]:bg-[var(--muted)] [&:not(:disabled):active]:border-brand",
    danger: "bg-red-700 text-white hover:bg-red-800 active:bg-red-900 disabled:bg-red-700",
  }}, defaultVariants: {tone:"primary"},
});

export function ActionLink({href, tone, className, children, ...props}: React.ComponentProps<typeof Link> & VariantProps<typeof action>) {
  return <Link href={href} className={cn(action({tone}), className)} {...props}>{children}</Link>;
}

export function LearningPage({className, children}: {className?: string; children: ReactNode}) {
  return <div className="h-full overflow-y-auto">
    <div className={cn("learning-page-content mx-auto max-w-6xl", className)}>{children}</div>
  </div>;
}

export function LearningError({text, modelSettings}: {text: string; modelSettings?: boolean}) {
  if (!text) return null;
  return <div role="alert" className="my-4 flex flex-wrap items-center gap-2 rounded-xl bg-amber-500/10 p-4 text-sm">
    <AlertCircle size={17} aria-hidden="true"/><span className="min-w-0 break-words">{text}</span>
    {(modelSettings ?? /尚未配置模型|未配置模型|连接一个 AI 模型|API Key/.test(text)) &&
      <Link href="/settings/providers" className="text-[var(--link)] underline">模型设置</Link>}
  </div>;
}

type Props = ButtonHTMLAttributes<HTMLButtonElement> & VariantProps<typeof action> & {busy?: boolean};
export function Action({busy, disabled, tone, className, children, ...props}: Props) {
  return <button type="button" {...props} aria-busy={!!busy} disabled={busy || disabled} className={cn(action({tone}), className)}>
    {busy && <Loader2 size={16} className="animate-spin"/>}{children}
  </button>;
}
