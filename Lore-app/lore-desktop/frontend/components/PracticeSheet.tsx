"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { BookOpen, Check, ChevronLeft, ChevronRight } from "lucide-react";
import { api } from "@/lib/api";
import { friendlyError, type PracticeState } from "@/lib/learning";
import { useWorkspace } from "@/lib/workspace";
import { Action, cn, LearningError } from "./LearningUI";
import { formatPracticeAnswer, PracticeQuestion, type QuestionProgress } from "./PracticeQuestion";
import Markdown from "./Markdown";
import { LessonNavigation } from "./CourseNavigation";
import { courseURL, practiceURL, readingURL } from "@/lib/courseRoutes";
import { useStudio } from "./CourseStudio";
import { olderLocalDrafts } from "@/lib/usePracticeDraft";
import type { GraphNode } from "@/lib/types";

export function PracticeSheet({embedded = false, onProgress: onLessonProgress}: {
  embedded?: boolean; onProgress?: (node: GraphNode) => void;
} = {}) {
  const params = useSearchParams();
  const {activeWorkspace} = useWorkspace();
  const slug = params.get("subject");
  const nodeId = params.get("node");
  if (!slug || !nodeId) return (
    <div className="grid h-full place-content-center gap-3 p-6">
      <p>从课件进入答题卡。</p>
      <Link href="/courses" className="text-[var(--link)] underline">返回课程库</Link>
    </div>
  );
  return <LessonPractice key={JSON.stringify([slug, nodeId, params.get("workspace") ?? activeWorkspace])}
    embedded={embedded} courseView={params.get("view") === "graph" ? "graph" : "outline"} slug={slug} nodeId={nodeId} workspace={params.get("workspace") ?? activeWorkspace}
    question={params.get("question")} version={params.get("practiceVersion")} anchor={params.get("anchor")}
    onLessonProgress={onLessonProgress}/>;
}

function LessonPractice({slug, nodeId, workspace, question, version, anchor, embedded, courseView, onLessonProgress}: {
  slug: string; nodeId: string; workspace: string | null; question: string | null; version: string | null; anchor: string | null; embedded: boolean; courseView: "outline" | "graph";
  onLessonProgress?: (node: GraphNode) => void;
}) {
  const router = useRouter();
  const {refreshSubjects} = useWorkspace();
  const target = {slug, id: nodeId, title: "", workspace, courseView};
  const reading = readingURL(target, question && version ? {question, version} : undefined);
  const job = useStudio()?.job;
  const refreshed = job?.ready && job.course?.target.slug === slug && job.course?.target.id === nodeId;
  const [sheet, setSheet] = useState<PracticeState>();
  const [error, setError] = useState("");
  const [outdated, setOutdated] = useState(false);
  const [request, setRequest] = useState(0);
  const [syncEpoch, setSyncEpoch] = useState(0);
  const knownVersion = useRef<string | undefined>(undefined);

  const [progress, setProgress] = useState<Record<string, QuestionProgress>>({});
  const [localHistory, setLocalHistory] = useState<ReturnType<typeof olderLocalDrafts>>([]);
  const sheetVersion = sheet?.version;
  useEffect(() => {
    if (sheetVersion) setLocalHistory(olderLocalDrafts(slug, nodeId, workspace, sheetVersion));
  }, [slug, nodeId, workspace, sheetVersion]);
  const onProgress = useCallback((id: string, value: QuestionProgress) => {
    setProgress(previous => previous[id]?.draft === value.draft && previous[id]?.submitted === value.submitted
      ? previous : {...previous, [id]: value});
  }, [setProgress]);

  useEffect(() => {
    let active = true;
    let fetching = false;
    let pending = false;
    const controller = new AbortController();
    async function load() {
      if (fetching) {pending = true; return;}
      fetching = true;
      try {
        const next = await api.getPracticeState(slug, nodeId, controller.signal);
        if (!active) return;
        if (knownVersion.current && knownVersion.current !== next.version) setOutdated(true);
        else {
          knownVersion.current = next.version;
          setSheet(next);
          setOutdated(false);
        }
        setError("");
      } catch (err) {
        if (active) setError(friendlyError(err));
      } finally {
        fetching = false;
        if (active && pending) {pending = false; void load();}
      }
    }
    const sync = () => { void load(); };
    void load();
    window.addEventListener("lore-sync", sync);
    return () => {
      active = false;
      controller.abort();
      window.removeEventListener("lore-sync", sync);
    };
  }, [slug, nodeId, request, syncEpoch, refreshed]);

  useEffect(() => {
    const applied = () => setSyncEpoch(previous => previous + 1);
    window.addEventListener("lore-sync-applied", applied);
    return () => window.removeEventListener("lore-sync-applied", applied);
  }, []);

  useEffect(() => {
    function back(event: KeyboardEvent) {
      if (event.key === "Escape" && !event.isComposing && !event.defaultPrevented && !document.querySelector("dialog[open]")) {
        router.push(reading, {scroll: false});
      }
    }
    window.addEventListener("keydown", back);
    return () => window.removeEventListener("keydown", back);
  }, [router, reading]);

  const allItems = sheet?.items ?? [];
  const assessment = !!sheet?.checkpoint && anchor === "独立验收";
  const items = assessment ? allItems.filter(item => item.checkpoint) : allItems;
  const requested = question && (!version || sheet?.version === version)
    ? items.find(item => item.id === question) : undefined;
  const selected = requested ?? items.find(item => item.anchor === anchor)
    ?? items.find(item => !!sheet?.drafts[item.id]?.value)
    ?? items.find(item => !sheet?.results[item.id]) ?? items[0];
  const index = selected ? items.indexOf(selected) : -1;
  const completed = items.filter(item => progress[item.id]?.submitted ?? !!sheet?.results[item.id]).length;

  function pick(item: (typeof items)[number] | undefined) {
    if (!item || !sheet) return;
    window.history.replaceState(null, "", practiceURL(target, {question: item.id, version: sheet.version}, anchor ?? undefined));
  }

  useEffect(() => {
    if (selected && sheet && (!question || !version)) {
      window.history.replaceState(null, "", practiceURL({slug, id: nodeId, title: "", workspace, courseView},
        {question: selected.id, version: sheet.version}, anchor ?? undefined));
    }
  }, [selected, sheet, question, version, slug, nodeId, workspace, courseView, anchor]);

  async function completeCheckpoint(operation: string, checked: number[]) {
    await api.startLearning(slug, nodeId, workspace);
    const {node} = await api.updateNodeProgress(slug, nodeId, {
      status: "已学完", checkpoint_operation: operation, checkpoint_criteria: checked,
    }, workspace);
    setSheet(previous => previous ? {...previous, lesson: {...previous.lesson, completed: true}} : previous);
    onLessonProgress?.(node);
    void refreshSubjects();
  }

  return <div className="practice-board flex h-full min-w-0 flex-col bg-[var(--surface-canvas)]">
    {!embedded && <LessonNavigation target={{...target, title: sheet?.lesson.title || ""}} view="practice"/>}
    <div className="min-h-0 flex-1 overflow-y-auto">
      <div className="practice-layout mx-auto grid max-w-[1450px] gap-4 px-4 py-5 sm:px-7">
        {items.length > 0 && <nav aria-label="题号导航" className="min-w-0 self-start rounded-2xl border border-[var(--border)] bg-[var(--surface-card)] p-4">
          <p className="mb-3 text-sm font-semibold">已提交 {completed} / {items.length} 题</p>
          <progress aria-label="答题进度" className="course-progress mb-3" max={items.length} value={completed}/>
          <div className="flex flex-wrap gap-2">
            {items.map((item, i) => {
              const state = progress[item.id];
              const draft = state?.draft ?? !!sheet?.drafts[item.id]?.value;
              const submitted = state?.submitted ?? !!sheet?.results[item.id];
              const status = draft ? "草稿" : submitted ? "已提交" : "未作答";
              return <button type="button" key={item.id} onClick={() => pick(item)}
                aria-current={selected?.id === item.id ? "step" : undefined} aria-label={`第 ${i + 1} 题，${item.checkpoint ? "独立验收，" : ""}${status}`}
                className={cn("inline-flex min-h-10 min-w-10 items-center justify-center gap-0.5 rounded-lg border px-1.5 text-sm",
                  selected?.id === item.id ? "border-brand bg-brand/10 font-bold text-[var(--link)]"
                    : "border-[var(--border)] hover:bg-[var(--muted)]")}>
                {i + 1}{draft ? <span aria-hidden="true" className="ml-0.5 h-1.5 w-1.5 rounded-full bg-amber-500"/>
                  : submitted && <Check size={12} aria-hidden="true"/>}
              </button>;
            })}
          </div>
          <p className="mt-3 text-xs opacity-70">圆点为草稿，勾号为已提交</p>
        </nav>}
        <section aria-label="作答区" className="min-w-0 space-y-4">
          {error && <LearningError text={error}/>}
          {(error || outdated) && <div className="space-y-2">
            {outdated && <p role="status" className="text-sm">题库有新版本。当前草稿仍可从历史记录查看。</p>}
            <Action tone="subtle" onClick={() => {
              knownVersion.current = undefined;
              setProgress({});
              setRequest(value => value + 1);
            }}>重新读取题库</Action>
          </div>}
          {!error && !sheet && <p role="status" className="text-sm">正在读取题目…</p>}
          {sheet && question && !requested && <p role="status" className="text-sm">原题已更新，当前显示最新题库。</p>}
          {sheet && items.length === 0 && (sheet.lesson.availability?.state === "ready"
            ? <p className="rounded-xl border p-4">本课没有随堂练习，可返回课件继续学习。</p>
            : <Link href={courseURL(slug, workspace, nodeId, courseView)} className="text-[var(--link)] underline">返回课程大纲</Link>)}
          {selected?.checkpoint && sheet?.checkpoint && <section aria-labelledby="independent-task" className="space-y-2 rounded-2xl border bg-[var(--surface-card)] p-4 text-sm">
            <h2 id="independent-task" className="font-semibold">独立验收</h2>
            <p>{sheet.checkpoint.task}</p>
            <p className="opacity-80">达标证据 · {sheet.checkpoint.evidence}</p>
            {sheet.checkpoint.lab_task && <details className="border-t pt-2">
              <summary className="cursor-pointer text-[var(--link)]">展开实操任务与自查说明</summary>
              <div className="mt-2"><Markdown content={sheet.checkpoint.lab_task}/></div>
            </details>}
          </section>}
          {sheet && items.map((item, i) => <div key={JSON.stringify([sheet.version, item.id])} hidden={item.id !== selected?.id}>
            <PracticeQuestion slug={slug} nodeId={nodeId} workspace={workspace} item={item} version={sheet.version} number={i + 1}
              remoteDraft={sheet.drafts[item.id]} remoteResult={sheet.results[item.id]} outdated={outdated}
              onProgress={onProgress}
              completed={sheet.lesson.completed} onComplete={item.checkpoint ? completeCheckpoint : undefined}/>
          </div>)}
          {selected && <div className="flex flex-wrap justify-between gap-3">
            <Action tone="subtle" disabled={index === 0} onClick={() => pick(items[index - 1])}>
              <ChevronLeft size={16} aria-hidden="true"/>上一题
            </Action>
            <Action tone="subtle" disabled={index >= items.length - 1} onClick={() => pick(items[index + 1])}>
              下一题<ChevronRight size={16} aria-hidden="true"/>
            </Action>
          </div>}
        </section>
        {sheet && <aside aria-label="课时资料" className="min-w-0 self-start rounded-2xl border border-[var(--border)] bg-[var(--surface-card)] p-4">
          <h2 className="flex items-center gap-2 text-sm font-semibold"><BookOpen size={16} aria-hidden="true"/>课时资料</h2>
          {sheet.lesson.objective && <div className="mt-3 text-sm"><Markdown content={sheet.lesson.objective}/></div>}
          {selected?.anchor && <Link className="mt-3 block break-words border-t pt-3 text-sm text-[var(--link)] underline"
            href={readingURL(target, {question: selected.id, version: sheet.version}, selected.anchor)} scroll={false}>查看原文 · {selected.anchor}</Link>}
          {(sheet.history.length > 0 || localHistory.length > 0) && <details className="mt-4 border-t border-[var(--border)] pt-3 text-sm">
            <summary className="cursor-pointer text-[var(--link)]">旧版草稿和作答</summary>
            <ul className="mt-2 space-y-2">
              {sheet.history.map((entry, i) => <li key={i} className="rounded-lg bg-[var(--muted)] p-2">
                <p>{entry.kind === "draft" ? "旧草稿" : "旧作答"} · {entry.question}</p>
                <p className="whitespace-pre-wrap break-words">{formatPracticeAnswer(entry.value)}</p>
              </li>)}
              {localHistory.map(entry => <li key={JSON.stringify([entry.version, entry.question])} className="rounded-lg bg-[var(--muted)] p-2">
                <p>未同步的旧草稿 · {entry.question}</p>
                <p className="whitespace-pre-wrap break-words">{formatPracticeAnswer(entry.value)}</p>
              </li>)}
            </ul>
          </details>}
        </aside>}
      </div>
    </div>
  </div>;
}
