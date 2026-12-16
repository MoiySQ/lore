"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { COURSE_CREATE_URL } from "@/lib/courseRoutes";
import { api } from "@/lib/api";
import { friendlyError, lessonURL, type CourseJob } from "@/lib/learning";
import { useStudio } from "./CourseStudio";
import { Action } from "./LearningUI";

export function CourseJobHistory({slug}: {slug: string}) {
  const {job, busy, retry} = useStudio();
  const [open, setOpen] = useState(false);
  const [history, setHistory] = useState<CourseJob[]>();
  const [error, setError] = useState("");
  const [retrying, setRetrying] = useState("");
  const [requests, setRequests] = useState(0);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    api.getLessonJobHistory(slug, controller.signal).then(rows => {
      if (!controller.signal.aborted) {
        setHistory(rows);
        setError("");
      }
    }).catch(err => {
      if (!controller.signal.aborted) setError(friendlyError(err));
    });
    return () => controller.abort();
  }, [open, slug, requests, job?.id, job?.status]);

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

  return <details className="shrink-0 border-b border-[var(--border)] px-4 py-2 text-sm"
    onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-[var(--link)]">课件生成记录</summary>
    {open && <div className="max-h-[min(40vh,22rem)] overflow-y-auto py-2">
      {error && <div role="alert" className="flex flex-wrap items-center gap-2">
        <span>{error}</span>
        <Action tone="subtle" onClick={() => setRequests(n => n + 1)}>刷新记录</Action>
      </div>}
      {!history && !error && <p role="status">正在读取生成记录…</p>}
      {history?.length === 0 && <p>这门课还没有生成记录。</p>}
      {!!history?.length && <ul className="divide-y divide-[var(--border)]">
        {history.map(entry => <li key={entry.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
          <div className="min-w-0">
            <p className="break-words font-medium">{entry.course?.target.title || entry.goal || "课程准备"}</p>
            <p className="break-words opacity-75">{entry.stage}</p>
            {entry.error && <p className="break-words">{entry.error}</p>}
          </div>
          {entry.ready && entry.course
            ? <Link className="text-[var(--link)] underline" href={lessonURL(entry.course.target)}>打开课件</Link>
            : (entry.status === "failed" || entry.status === "cancelled")
              ? <Action tone="subtle" busy={retrying === entry.id} disabled={busy || !!retrying}
                  onClick={() => void retryTask(entry.id)}>恢复任务</Action>
              : (entry.status === "queued" || entry.status === "running" || entry.status === "cancelling") &&
                <Link className="text-[var(--link)] underline" href={COURSE_CREATE_URL}>查看任务</Link>}
        </li>)}
      </ul>}
    </div>}
  </details>;
}
