"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import { friendlyError, practiceReviewURL, type PracticeReview } from "@/lib/learning";
import { Action } from "./LearningUI";

export function PracticeReviews() {
  const [items, setItems] = useState<PracticeReview[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState("");
  const [open, setOpen] = useState(false);
  useEffect(() => {
    if (!open) return;
    let controller: AbortController | undefined;
    function load() {
      controller?.abort();
      const current = new AbortController();
      controller = current;
      api.listPracticeReviews(current.signal).then(result => {
        if (!current.signal.aborted) {setItems(result.items); setError("");}
      }).catch(err => {
        if (!current.signal.aborted) setError(friendlyError(err));
      });
    }
    load();
    window.addEventListener("studymate-sync-applied", load);
    return () => {
      controller?.abort();
      window.removeEventListener("studymate-sync-applied", load);
    };
  }, [open]);

  async function update(id: string, action: "postpone" | "close" | "reopen") {
    if (busy) return;
    setBusy(id);
    setError("");
    try {
      await api.updatePracticeReview(id, action);
      setItems((await api.listPracticeReviews()).items);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy("");
    }
  }

  return <details className="concept-reviews rounded-xl border bg-[var(--surface-card)] px-4 py-2.5"
    onToggle={event => setOpen(event.currentTarget.open)}>
    <summary className="cursor-pointer text-sm font-semibold">错题复习</summary>
    <div className="mt-3 max-h-72 space-y-3 overflow-y-auto" aria-label="错题复习">
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      {!items.length && !error && <p className="text-sm opacity-70">答题卡中加入概念本的题目会出现在这里。</p>}
      {items.map(review => <article key={review.id} className="rounded-xl border border-[var(--border)] p-3 text-sm">
        <h3 className="font-medium">{review.prompt}</h3>
        <p className="mt-1 break-words">上次作答　{review.mistake}</p>
        <p className="mt-1 break-words">复习要点　{review.explanation}</p>
        <p className="mt-2 opacity-75">{review.stale ? "旧版题目" : review.closed ? "已关闭复习" :
          review.due_on ? `下次复习 ${review.due_on}` : "已完成复习"}</p>
        {!review.stale && <div className="mt-2 flex flex-wrap items-center gap-3">
          <Link className="text-[var(--link)] underline" href={practiceReviewURL(review)}>回看原题</Link>
          {review.closed || !review.due_on
            ? <Action tone="subtle" busy={busy === review.id} onClick={() => void update(review.id, "reopen")}>重新安排</Action>
            : <>
              <Action tone="subtle" disabled={!!busy} onClick={() => void update(review.id, "postpone")}>延至明天</Action>
              <Action tone="subtle" disabled={!!busy} onClick={() => void update(review.id, "close")}>关闭复习</Action>
            </>}
        </div>}
      </article>)}
    </div>
  </details>;
}
