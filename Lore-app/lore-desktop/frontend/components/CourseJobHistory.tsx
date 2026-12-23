"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { COURSE_TASK_URL } from "@/lib/courseRoutes";
import { api } from "@/lib/api";
import { friendlyError, lessonURL, publicJobError, type CourseJob } from "@/lib/learning";
import { useStudio } from "./CourseStudio";
import { Action } from "./LearningUI";
import { RuntimeLogDownload } from "./RuntimeLogDownload";

export function CourseJobHistory({slug}: {slug?: string}) {
  const {job, busy, retry} = useStudio();
  const [open, setOpen] = useState(false);
  const [history, setHistory] = useState<CourseJob[]>();
  const [historySlug, setHistorySlug] = useState<string>();
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState("");
  const [requests, setRequests] = useState(0);
  const [summary, setSummary] = useState<CourseJob[]>();
  const [summaryOpen, setSummaryOpen] = useState(false);
  useEffect(() => {
    // A history panel can stay mounted while the selected course changes.
    // Clear the old rows immediately so they cannot be mistaken for the new
    // course while its request is still in flight.
    setHistorySlug(undefined);
    setError("");
    setRetrying("");
  }, [slug]);
  useEffect(() => {
    if (!open) return;
    if (!slug) {
      setHistory(undefined);
      setHistorySlug(undefined);
      setError("");
      return;
    }
    const controller = new AbortController();
    api.getLessonJobHistory(slug, controller.signal).then(rows => {
      if (!controller.signal.aborted) {
        setHistory(rows);
        setHistorySlug(slug);
        setError("");
      }
    }).catch(err => {
      if (!controller.signal.aborted) {
        setHistorySlug(slug);
        setError(friendlyError(err));
      }
    });
    return () => controller.abort();
  }, [open, slug, requests, job?.id, job?.status]);
  useEffect(() => {
    if (!summaryOpen || typeof api.getCourseJobSummary !== "function") return;
    const controller = new AbortController();
    api.getCourseJobSummary(12, 0, controller.signal)
      .then(result => { if (!controller.signal.aborted) setSummary(result.items); })
      .catch(() => { if (!controller.signal.aborted) setSummary([]); });
    return () => controller.abort();
  }, [summaryOpen, requests, job?.id, job?.status]);

  async function retryTask(id: string) {
    setRetrying(id);
    setError("");
    try {
      await retry(id);
      setRequests(n => n + 1);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setRetrying("");
    }
  }

  // `useEffect` cleanup runs after the render that receives a new slug. The
  // loaded slug keeps stale rows and errors out of that render synchronously.
  const currentHistory = historySlug === slug ? history : undefined;
  const currentError = historySlug === slug ? error : "";
  return <section className="course-job-history text-sm" aria-label="开课任务记录">
    <details className="mb-1" onToggle={event => setSummaryOpen(event.currentTarget.open)}>
      <summary className="cursor-pointer text-[var(--link)]">全部开课任务</summary>
      {summaryOpen && <div className="mt-2 max-h-[min(36vh,20rem)] overflow-y-auto rounded-xl border" style={{borderColor: "var(--border)"}}>
        {!summary && <p role="status" className="p-3">正在读取任务…</p>}
        {summary?.length === 0 && <p className="p-3 opacity-70">还没有开课任务。</p>}
        {summary && summary.length > 0 && <ul className="divide-y divide-[var(--border)]">
          {summary.map(entry => <li key={entry.id} className="flex items-center gap-2 px-3 py-2">
            <span className={`h-2 w-2 shrink-0 rounded-full ${entry.status === "ready" ? "bg-emerald-500" :
              entry.status === "failed" ? "bg-red-500" : "bg-blue-500"}`} aria-hidden="true"/>
            <span className="min-w-0 flex-1 truncate">{entry.course?.name || entry.goal || "课程任务"}</span>
            <span className="shrink-0 text-xs opacity-70">{entry.status === "ready" ? "已完成" :
              entry.status === "failed" ? "失败" : entry.stage}</span>
            {entry.status === "failed" && <Action tone="subtle" busy={retrying === entry.id}
              disabled={busy || !!retrying} onClick={() => void retryTask(entry.id)}>恢复</Action>}
            {entry.status === "failed" && <RuntimeLogDownload jobId={entry.id}/>}
          </li>)}
        </ul>}
      </div>}
    </details>
    {slug && <details className="course-job-history-records"
    onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-[var(--link)]">课件生成记录</summary>
    {open && <div className="max-h-[min(40vh,22rem)] overflow-y-auto py-2">
      {currentError && <div role="alert" className="flex flex-wrap items-center gap-2">
        <span>{currentError}</span>
        <Action tone="subtle" onClick={() => setRequests(n => n + 1)}>刷新记录</Action>
      </div>}
      {!currentHistory && !currentError && <p role="status">正在读取生成记录…</p>}
      {currentHistory?.length === 0 && <p>这门课还没有生成记录。</p>}
      {!!currentHistory?.length && <ul className="space-y-2">
        {currentHistory.map((entry, index) => <li key={entry.id} className="rounded-xl border px-3 py-2" style={{borderColor: "var(--border)"}}>
          <details open={index === 0 && entry.status !== "ready"}>
            <summary className="flex cursor-pointer list-none items-center justify-between gap-2">
              <span className="min-w-0 truncate font-medium">{entry.course?.target.title || entry.goal || "课程准备"}</span>
              <span className="shrink-0 text-xs opacity-70">{entry.status === "ready" ? "已完成" :
                entry.status === "failed" ? "失败" : entry.status}</span>
            </summary>
            <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          <div className="min-w-0">
            <p className="break-words opacity-75">{entry.stage}
              {entry.attempt && entry.attempt > 1 ? ` · 第 ${entry.attempt} 次` : ""}
            </p>
            {entry.metrics?.estimated_cost_usd != null &&
              <p className="text-xs opacity-60">预计成本 ${entry.metrics.estimated_cost_usd.toFixed(4)}</p>}
            {entry.fallback_model && <p className="text-xs text-[var(--link)]">已切换模型：{entry.fallback_model}</p>}
            {entry.error && <p className="break-words">{publicJobError(entry.error)}</p>}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {entry.ready && entry.course
              ? <Link className="text-[var(--link)] underline" href={lessonURL(entry.course.target)}>打开课件</Link>
              : (entry.status === "failed" || entry.status === "cancelled")
                ? <Action tone="subtle" busy={retrying === entry.id} disabled={busy || !!retrying}
                    onClick={() => void retryTask(entry.id)}>恢复任务</Action>
                : (entry.status === "queued" || entry.status === "running" || entry.status === "cancelling") &&
                  <Link className="text-[var(--link)] underline" href={COURSE_TASK_URL}>查看任务</Link>}
            {entry.status === "failed" && <RuntimeLogDownload jobId={entry.id}/>}
          </div>
            </div>
          </details>
        </li>)}
      </ul>}
    </div>}
    </details>
    }
  </section>;
}
