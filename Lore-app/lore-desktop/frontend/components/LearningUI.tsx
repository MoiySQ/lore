"use client";

import { cva, type VariantProps } from "class-variance-authority";
import { clsx, type ClassValue } from "clsx";
import { twMerge } from "tailwind-merge";
import { Loader2, AlertCircle } from "lucide-react";
import type { ButtonHTMLAttributes, ReactNode } from "react";
import Link from "next/link";

export function cn(...values: ClassValue[]) {
  return twMerge(clsx(values));
}

const action = cva("inline-flex min-h-11 items-center justify-center gap-2 rounded-xl px-5 py-2.5 text-sm font-medium transition-colors focus-visible:outline-2 focus-visible:outline-offset-4 disabled:cursor-not-allowed disabled:opacity-60", {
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
