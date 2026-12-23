"use client";

import { useState } from "react";
import { downloadRuntimeLog } from "@/lib/learning";
import { Action } from "./LearningUI";

/** 失败任务的运行日志下载：日志只进文件，不把技术细节展示给用户。 */
export function RuntimeLogDownload({jobId}: {jobId: string}) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  async function download() {
    setBusy(true);
    setError("");
    try {
      await downloadRuntimeLog(jobId);
    } catch {
      setError("运行日志暂时无法下载，请稍后重试。");
    } finally {
      setBusy(false);
    }
  }
  return <span className="inline-flex flex-wrap items-center gap-2">
    <Action tone="subtle" busy={busy} onClick={() => void download()}>下载运行日志</Action>
    {error && <span role="alert" className="text-xs opacity-70">{error}</span>}
  </span>;
}
