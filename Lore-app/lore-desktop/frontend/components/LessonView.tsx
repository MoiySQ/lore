"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Check, Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { lessonURL, practiceURL } from "@/lib/learning";
import { useWorkspace } from "@/lib/workspace";
import { useReadingBookmark } from "@/lib/useReadingBookmark";
import { LessonNavigation } from "./CourseNavigation";
import { courseURL, type LessonTarget } from "@/lib/courseRoutes";
import { Action, ActionLink, LearningError } from "./LearningUI";
import { useStudio } from "./CourseStudio";
import { LessonReader } from "./LessonReader";
import type { GraphNode, LessonMaterials, LessonReading, LessonRecommendation } from "@/lib/types";

export function LessonView({embedded = false, completed = false, openAnchor, onProgress}: {
  embedded?: boolean; completed?: boolean; openAnchor?: string | null; onProgress?: (node: GraphNode) => void;
} = {}) {
  const searchParams = useSearchParams();
  const router = useRouter();
  const { activeWorkspace, refreshSubjects } = useWorkspace();

  const subject = searchParams.get("subject");
  const nodeId = searchParams.get("node");
  const question = searchParams.get("question");
  const practiceVersion = searchParams.get("practiceVersion");
  // 课件所属工作区：优先 URL 显式携带（从节点详情跳来时带上），否则用会话当前工作区
  const courseView = searchParams.get("view") === "graph" ? "graph" : "outline";
  const workspace = searchParams.get("workspace") ?? activeWorkspace;

  const studio = useStudio();
  const job = studio?.job;
  const generated = job?.ready && job.course?.target.slug === subject && job.course?.target.id === nodeId;
  const [snapshot, setSnapshot] = useState<{key: string; lesson: LessonMaterials; reading?: LessonReading}>();
  const [error, setError] = useState<string | null>(null);
  const [recommendation, setRecommendation] = useState<LessonRecommendation>();
  const [readerAttempt, setReaderAttempt] = useState(0);
  const [scroll, setScroll] = useState<HTMLDivElement | null>(null);
  const [completedNode, setCompletedNode] = useState("");
  const lessonKey = `${workspace ?? ""}:${subject}:${nodeId}`;
  const lessonCompleted = completed || completedNode === lessonKey;
  const [readingPositionError, setReadingPositionError] = useState("");
  const [restoreError, setRestoreError] = useState("");
  const [startedNode, setStartedNode] = useState("");
  const match = snapshot?.key === lessonKey ? snapshot : undefined;
  const lesson = match?.lesson;
  const reading = match?.reading;
  const missingLab = lesson?.availability.missing.some(path => path.startsWith("lab/")) ?? false;
  const checkpoint = lesson?.checkpoint_anchor;
  useReadingBookmark(reading ? scroll : null, subject, nodeId, reading?.version ?? null, openAnchor ?? null, setRestoreError);

  useEffect(() => {
    if (!subject || !nodeId) return;
    const controller = new AbortController();
    setError(null);
    setRestoreError("");
    setSnapshot(undefined);
    async function load(slug: string, id: string) {
      try {
        const lesson = await api.getLessonMaterials(slug, id, workspace);
        if (controller.signal.aborted) return;
        const reading = lesson.readable && lesson.availability.state === "ready"
          ? await api.readLesson(slug, id, workspace, controller.signal) : undefined;
        if (!controller.signal.aborted) setSnapshot({key: lessonKey, lesson, reading});
      } catch (err) {
        if (!controller.signal.aborted) setError(err instanceof Error ? err.message : String(err));
      }
    }
    void load(subject, nodeId);
    return () => controller.abort();
  }, [subject, nodeId, workspace, lessonKey, readerAttempt, generated]);

  useEffect(() => {
    setRecommendation(undefined);
    if (!subject || !nodeId || !reading) return;
    let active = true;
    api.getLessonRecommendation(subject, nodeId, workspace).then(result => {
      if (active) setRecommendation(result);
    }).catch(() => undefined);
    return () => { active = false; };
  }, [subject, nodeId, workspace, lessonCompleted, reading]);

  useEffect(() => {
    if (!embedded && subject && nodeId && question && practiceVersion) {
      router.replace(practiceURL({slug: subject, id: nodeId, title: "", workspace, courseView}, {question, version: practiceVersion}));
    }
  }, [embedded, subject, nodeId, workspace, question, practiceVersion, router, courseView]);

  const nextLesson = recommendation?.target;
  useEffect(() => {
    if (!subject || !nodeId || !reading) return;
    let active = true;
    let retry: ReturnType<typeof setTimeout> | undefined;
    setReadingPositionError("");

    async function savePosition(slug: string, nodeId: string, retryOnce = true) {
      try {
        const {node} = await api.startLearning(slug, nodeId, workspace);
        if (!active) return;
        onProgress?.(node);
        if (node.status === "已学完") setCompletedNode(lessonKey);
        else await api.updateReadingPosition(slug, nodeId);
        if (active) setStartedNode(lessonKey);
      } catch {
        if (!active) return;
        if (retryOnce) retry = setTimeout(() => void savePosition(slug, nodeId, false), 800);
        else setReadingPositionError("阅读进度暂未保存，重新打开本课时会再同步。");
      }
    }

    void savePosition(subject, nodeId);
    return () => {active = false; clearTimeout(retry);};
  }, [reading, lessonKey, subject, nodeId, workspace, onProgress]);

  useEffect(() => {
    if (!subject || !nodeId || checkpoint || missingLab || !reading || !scroll ||
        startedNode !== lessonKey || lessonCompleted) return;

    let active = true;
    let saving = false;
    let interacted = false;
    const pointer = () => {interacted = true;};
    async function recordEnd(event: Event) {
      if (saving || !scroll || document.hidden) return;
      // A short page can already fit the reader. Require a deliberate navigation
      // gesture there, just as a long page requires scrolling to its end.
      if (event.type === "wheel" && (event as WheelEvent).deltaY <= 0) return;
      if (event.type === "keydown" && !["End", "PageDown", "ArrowDown", " "].includes((event as KeyboardEvent).key)) return;
      if (event.type !== "scroll") interacted = true;
      if (!interacted) return;
      if (scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop > 24) return;
      saving = true;
      try {
        const {node} = await api.updateNodeProgress(subject!, nodeId!, {status: "已学完"}, workspace);
        if (active) {
          setReadingPositionError("");
          setCompletedNode(lessonKey);
          onProgress?.(node);
        }
        void refreshSubjects();
      } catch {
        if (active) setReadingPositionError("阅读进度暂未保存，继续阅读时会再同步。");
        saving = false;
      }
    }

    scroll.addEventListener("scroll", recordEnd, {passive: true});
    scroll.addEventListener("wheel", recordEnd, {passive: true});
    scroll.addEventListener("pointerdown", pointer);
    scroll.addEventListener("keydown", recordEnd);
    return () => {
      active = false;
      scroll.removeEventListener("scroll", recordEnd);
      scroll.removeEventListener("wheel", recordEnd);
      scroll.removeEventListener("pointerdown", pointer);
      scroll.removeEventListener("keydown", recordEnd);
    };
  }, [subject, nodeId, checkpoint, missingLab, reading, scroll, lessonKey, startedNode,
    lessonCompleted, workspace, onProgress, refreshSubjects]);

  if (!subject || !nodeId) return <div className="p-6"><ActionLink href="/courses">从课程大纲选择课时</ActionLink></div>;
  const target: LessonTarget = {slug: subject, id: nodeId, title: lesson?.title || "", workspace, courseView};
  const checkpointHref = practiceURL(target, undefined, checkpoint ?? undefined);
  async function markReadingComplete() {
    if (lessonCompleted || checkpoint || missingLab) return;
    try {
      const {node} = await api.updateNodeProgress(subject!, nodeId!, {status: "已学完"}, workspace);
      setReadingPositionError("");
      setCompletedNode(lessonKey);
      onProgress?.(node);
      void refreshSubjects();
    } catch {
      setReadingPositionError("阅读进度暂未保存，请稍后重试。");
    }
  }

  return <div className="flex h-full min-w-0 flex-col overflow-hidden">
      {!embedded && <LessonNavigation target={target} view="reading" courseTitle={lesson?.course_title}
        showPractice={!!checkpoint}/>}
      {reading && lesson ? (
        <div key={lessonKey} ref={setScroll} tabIndex={0} aria-label="课件阅读区"
          className="min-h-0 min-w-0 flex-1 overflow-auto">
          <LessonReader key={reading.practice_version ?? reading.version} reading={reading} fileUrl={api.courseFileUrl(subject, lesson.file, workspace)}
            target={{slug: subject, node: nodeId, workspace}}
            checkpoint={checkpoint} checkpointHref={checkpointHref}/>
        </div>
      ) : (
        <div className="flex min-h-0 flex-1 flex-col items-center justify-center gap-2 px-6 text-center">
          {error ? <><LearningError text={error}/><Action tone="subtle" onClick={() => setReaderAttempt(value => value + 1)}>重新加载课件</Action></>
            : lesson ? <ActionLink href={courseURL(subject, workspace, nodeId, courseView)}>返回课程大纲</ActionLink>
            : <p role="status" className="flex items-center gap-2 text-sm"><Loader2 size={16} className="animate-spin"/>正在打开课件…</p>}
        </div>
      )}
      {restoreError && <p role="status" className="border-t px-4 py-2 text-sm">{restoreError}</p>}
      {lesson && reading && (
        <footer className="flex flex-wrap items-center justify-end gap-3 border-t border-[var(--border)] px-4 py-2">
          {readingPositionError && <span role="status" className="text-sm opacity-75">{readingPositionError}</span>}
          {lessonCompleted
            ? <span role="status" className="mr-auto flex items-center gap-2 text-sm text-[var(--link)]"><Check size={16}/>本课已完成</span>
            : checkpoint ? <>
                <span className="mr-auto text-sm opacity-75">完成独立验收后解锁后续课时</span>
                {lesson.has_quiz && !missingLab && <Link className="rounded-xl bg-brand px-4 py-2 text-sm text-white"
                  href={checkpointHref}>
                  开始独立验收
                </Link>}
              </> : <button type="button" className="mr-auto rounded-xl bg-brand px-4 py-2 text-sm text-white"
                onClick={() => void markReadingComplete()}>
                标记本课已完成
              </button>}
          {lessonCompleted && recommendation?.action === "blocked" && <span className="text-sm">{recommendation.reason}</span>}
          {checkpoint && lessonCompleted && recommendation?.action === "review" &&
            <Link href={courseURL(subject, workspace)} className="text-sm text-[var(--link)] underline">回顾课程成果</Link>}
          {nextLesson && (!checkpoint || lessonCompleted) && <ActionLink tone="subtle"
            href={recommendation?.availability?.state === "ready" ? lessonURL({...nextLesson, slug: subject, workspace, courseView}) : courseURL(subject, workspace, nextLesson.id, courseView)}>
            {recommendation?.action === "catch_up" ? recommendation.reason : "继续下一课"}
          </ActionLink>}
        </footer>
      )}
    </div>;
}
