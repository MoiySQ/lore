"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { api } from "@/lib/api";

type Runtime = {shared: boolean; desktop?: boolean; name?: string; ai_setup_completed?: boolean};
type RuntimeCapabilities = {courseJobs: boolean; practice: boolean; sync: boolean};
const RuntimeContext = createContext<Runtime & {capabilities?: RuntimeCapabilities; dismissAISetup?: () => Promise<void>}>({shared: false});
export const useRuntime = () => useContext(RuntimeContext);

export function RuntimeGate({children}: {children: ReactNode}) {
  const [retry, setRetry] = useState(0);
  const [runtime, setRuntime] = useState<Runtime>();
  const [error, setError] = useState("");
  async function dismissAISetup() {
    await api.completeOnboarding();
    setRuntime(current => current ? {...current, ai_setup_completed: true} : current);
  }

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/runtime", {cache: "no-store", signal: controller.signal}).then(async response => {
      if (!response.ok) throw Error("无法连接本机学习服务。");
      const data = await response.json();
      if (controller.signal.aborted) return;
      document.documentElement.dataset.account = "shared";
      setRuntime(data);
      setError("");
    }).catch(err => {if (!controller.signal.aborted) setError(err.message);});
    return () => controller.abort();
  }, [retry]);
  const current = runtime ?? {shared: true};
  const capabilities = {courseJobs: current.shared, practice: current.shared, sync: current.desktop === true};
  return <RuntimeContext.Provider value={{...current, capabilities, dismissAISetup}}>
    {children}
    {error && <aside role="alert" className="fixed bottom-4 right-4 z-50 flex max-w-[calc(100%-2rem)] items-center gap-3 rounded-xl border bg-[var(--surface-card)] p-3 text-sm shadow-lg">
      <span>{error}</span>
      <button type="button" className="shrink-0 text-[var(--link)] underline"
        onClick={() => {setError(""); setRetry(value => value + 1);}}>重新连接</button>
    </aside>}
  </RuntimeContext.Provider>;
}

export function RuntimeFooter({collapsed}: {collapsed: boolean}) {
  return collapsed ? null : <p className="mt-3 border-t border-[var(--border)] pt-3 text-center text-xs opacity-60">本机学习空间</p>;
}
