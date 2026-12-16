"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import clsx from "clsx";
import { Check, ListChecks, Loader2 } from "lucide-react";
import { api } from "@/lib/api";
import { connectDesktopReader, focusExportedLesson, lessonURL, openCourseSource, practiceURL } from "@/lib/learning";
import { useWorkspace } from "@/lib/workspace";
import { useReadingBookmark } from "@/lib/useReadingBookmark";
import { useRuntime } from "./Runtime";
import { LessonNavigation } from "./CourseNavigation";
import { courseURL, type LessonTarget } from "@/lib/courseRoutes";
import { Action, ActionLink, LearningError } from "./LearningUI";
import { useStudio } from "./CourseStudio";
import { GradingPanel } from "./GradingPanel";
import type { GraphNode, LessonInfo, LessonMaterials, LessonRecommendation } from "@/lib/types";

const readerColors = {
  "--dsw-alias-bg-base": "--surface-card",
  "--dsw-alias-bg-layer-1": "--surface-card",
  "--dsw-alias-bg-layer-2": "--surface-subtle",
  "--dsw-alias-border-l1": "--border",
  "--dsw-alias-border-l2": "--border",
  "--dsw-alias-interactive-bg-hover": "--muted",
  "--dsw-alias-label-primary": "--foreground",
  "--dsw-alias-label-secondary": "--foreground",
  "--dsw-alias-link": "--link",
  "--dsw-alias-brand-primary": "--link",
} as const;

export function LessonView({embedded = false, completed = false, openAnchor, onProgress}: {
  embedded?: boolean; completed?: boolean; openAnchor?: string | null; onProgress?: (node: GraphNode) => void;
} = {}) {
  const { shared, capabilities } = useRuntime();
  const practiceEnabled = capabilities?.practice ?? shared;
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
  const [materials, setMaterials] = useState<LessonMaterials>();
  const [lessons, setLessons] = useState<LessonInfo[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [panel, setPanel] = useState<{key: string; open: boolean}>();
  // 阅读入口 = 导出应用（上游 sm-export 产物，含判分；后端按需导出 + 缓存命中）。
  const [readingSrc, setReadingSrc] = useState<string | null>(null);
  const [readerVersion, setReaderVersion] = useState<string | null>(null);
  const [recommendation, setRecommendation] = useState<LessonRecommendation>();
  const [readingConfirmed, setReadingConfirmed] = useState("");
  const [readerError, setReaderError] = useState(false);
  const [readerAttempt, setReaderAttempt] = useState(0);
  const frame = useRef<HTMLIFrameElement>(null);
  const [loadedFrame, setLoadedFrame] = useState<HTMLIFrameElement | null>(null);
  const [completedNode, setCompletedNode] = useState("");
  const lessonKey = `${workspace ?? ""}:${subject}:${nodeId}`;
  const lessonCompleted = completed || completedNode === lessonKey;
  const [readingPositionError, setReadingPositionError] = useState("");
  const [restoreError, setRestoreError] = useState("");
  const [startedNode, setStartedNode] = useState("");
  useEffect(() => {
    setRecommendation(undefined);
    if (!shared || !subject || !nodeId || materials?.node_id !== nodeId || !materials.readable) return;
    let active = true;
    api.getLessonRecommendation(subject, nodeId, workspace).then(result => {
      if (active) setRecommendation(result);
    }).catch(() => undefined);
    return () => { active = false; };
  }, [shared, subject, nodeId, workspace, lessonCompleted, materials]);

  useEffect(() => {
    if (!subject || !nodeId) return;
    let active = true;
    setError(null);
    setReadingSrc(null);
    setReaderVersion(null);
    setMaterials(undefined);
    setLessons(null);
    async function load(slug: string, id: string) {
      try {
        if (shared) {
          const snapshot = await api.getLessonMaterials(slug, id, workspace);
          if (!active) return;
          setMaterials(snapshot);
          if (!snapshot.readable || snapshot.availability.state !== "ready") return;
        } else {
          const list = await api.listLessons(slug, workspace);
          if (!active) return;
          setLessons(list.lessons);
          if (!list.lessons.some(item => item.node_id === id)) return;
        }
        const info = await api.getReading(slug, workspace);
        if (active) {setReadingSrc(info.url); setReaderVersion(info.version ?? null);}
      } catch (err) {
        if (active) setError(err instanceof Error ? err.message : String(err));
      }
    }
    void load(subject, nodeId);
    return () => {active = false;};
  }, [shared, subject, nodeId, workspace, readerAttempt, generated]);

  const lesson = useMemo(
    () => materials?.node_id === nodeId ? materials : lessons?.find(item => item.node_id === nodeId),
    [materials, lessons, nodeId],
  );
  const missingLab = lesson?.availability?.missing?.some(path => path.startsWith("lab/")) ?? false;
  const checkpoint = lesson?.checkpoint_anchor;
  const panelKey = JSON.stringify([lessonKey, shared, question, practiceVersion]);
  const panelOpen = panel?.key === panelKey && panel.open;
  const showPanel = !shared && panelOpen;
  useReadingBookmark(shared && readingConfirmed === lessonKey ? loadedFrame : null,
    subject, nodeId, readerVersion, openAnchor ?? null, setRestoreError);

  useEffect(() => {
    if (!embedded && practiceEnabled && subject && nodeId && question && practiceVersion) {
      router.replace(practiceURL({slug: subject, id: nodeId, title: "", workspace, courseView}, {question, version: practiceVersion}));
    }
  }, [embedded, practiceEnabled, subject, nodeId, workspace, question, practiceVersion, router, courseView]);

  const nextLesson = recommendation?.target;
  useEffect(() => {
    const document = loadedFrame?.contentDocument;
    if (!document) return;
    function openSource(event: MouseEvent) {
      const anchor = (event.target as Element | null)?.closest?.<HTMLAnchorElement>(".lesson-resources a[href]");
      if (!anchor) return;
      const url = new URL(anchor.href);
      if (!["https:", "http:"].includes(url.protocol) || url.origin === window.location.origin) return;
      event.preventDefault();
      event.stopPropagation();
      openCourseSource(url);
    }
    document.addEventListener("click", openSource, true);
    const host = window.document.documentElement;
    function applyColors() {
      const styles = window.getComputedStyle(host);
      for (const [readerColor, hostColor] of Object.entries(readerColors)) {
        document!.body.style.setProperty(readerColor, styles.getPropertyValue(hostColor));
      }
      const dark = host.dataset.theme === "dark";
      document!.body.toggleAttribute("data-ds-dark-theme", dark);
      document!.documentElement.style.colorScheme = dark ? "dark" : "light";
    }
    const observer = new MutationObserver(applyColors);
    if (shared && document.body) {
      applyColors();
      observer.observe(host, {attributes: true, attributeFilter: ["data-theme", "data-palette"]});
    }
    return () => {
      observer.disconnect();
      document.removeEventListener("click", openSource, true);
    };
  }, [loadedFrame, readingSrc, shared]);

  useEffect(() => {
    setReaderError(false);
    setReadingConfirmed("");
    if (!shared || !subject || !lesson || !loadedFrame || loadedFrame !== frame.current) return;
    const onPosition = (visible: string | null) => {
      if (visible === nodeId) setReadingConfirmed(lessonKey);
      else {
        setReadingConfirmed("");
        if (visible) {
          setPanel(undefined);
          router.replace(lessonURL({slug: subject, id: visible, title: "", workspace, courseView}));
        }
      }
    };
    const onTimeout = () => setReaderError(true);
    return readerVersion && nodeId
      ? connectDesktopReader(loadedFrame, subject, readerVersion, nodeId, onPosition, onTimeout,
        lesson.has_quiz ? anchor => router.push(practiceURL({slug: subject, id: nodeId, title: lesson.title, workspace, courseView}, undefined, anchor)) : undefined, missingLab)
      : focusExportedLesson(loadedFrame, lesson, lessons ?? [lesson], onPosition, onTimeout);
  }, [shared, subject, workspace, lessons, lesson, loadedFrame, nodeId, lessonKey, readerVersion, router, missingLab, courseView]);

  useEffect(() => {
    if (!subject || !nodeId || !lesson || (shared && readingConfirmed !== lessonKey)) return;
    let active = true;
    let retry: ReturnType<typeof setTimeout> | undefined;
    setReadingPositionError("");

    async function savePosition(slug: string, nodeId: string, retryOnce = true) {
      try {
        const {node} = await api.startLearning(slug, nodeId, workspace);
        if (!active) return;
        onProgress?.(node);
        if (node.status === "已学完") setCompletedNode(lessonKey);
        else if (shared) await api.updateReadingPosition(slug, nodeId);
        if (active) setStartedNode(lessonKey);
      } catch {
        if (!active || !shared) return;
        if (retryOnce) retry = setTimeout(() => void savePosition(slug, nodeId, false), 800);
        else setReadingPositionError("阅读进度暂未保存，重新打开本课时会再同步。");
      }
    }

    void savePosition(subject, nodeId);
    return () => {active = false; clearTimeout(retry);};
  }, [lesson, lessonKey, subject, nodeId, workspace, shared, readingConfirmed, onProgress]);

  useEffect(() => {
    if (!shared || !subject || !nodeId || checkpoint || missingLab || lesson?.availability?.state !== "ready" ||
        readingConfirmed !== lessonKey || startedNode !== lessonKey || lessonCompleted) return;
    const document = loadedFrame?.contentDocument;
    const scroll = document?.querySelector<HTMLElement>(".smb-center__body");
    if (!scroll || !document) return;

    let active = true;
    let saving = false;
    let interacted = false;
    const pointer = () => {interacted = true;};
    async function recordEnd(event: Event) {
      if (saving || !scroll || document?.hidden) return;
      // A short page can already fit the reader. Require a deliberate navigation
      // gesture there, just as a long page requires scrolling to its end.
      if (event.type === "wheel" && (event as WheelEvent).deltaY <= 0) return;
      if (event.type === "keydown" && !["End", "PageDown", "ArrowDown", " "].includes((event as KeyboardEvent).key)) return;
      if (event.type !== "scroll") interacted = true;
      if (!interacted) return;
      if (scroll.scrollHeight - scroll.clientHeight - scroll.scrollTop > 24 ||
          !scroll.querySelector(".smb-doc")) return;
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
    document.addEventListener("keydown", recordEnd);
    return () => {
      active = false;
      scroll.removeEventListener("scroll", recordEnd);
      scroll.removeEventListener("wheel", recordEnd);
      scroll.removeEventListener("pointerdown", pointer);
      document.removeEventListener("keydown", recordEnd);
    };
  }, [shared, subject, nodeId, checkpoint, missingLab, lesson, readingConfirmed, lessonKey, startedNode,
    lessonCompleted, loadedFrame, workspace, onProgress, refreshSubjects]);

  if (!subject || !nodeId) return <div className="p-6"><ActionLink href="/courses">从课程大纲选择课时</ActionLink></div>;
  const target: LessonTarget = {slug: subject, id: nodeId, title: lesson?.title || "", workspace, courseView};
  const waitingForMaterials = materials?.node_id === nodeId && materials.availability.state !== "ready";

  return <div className="flex h-full min-w-0 flex-col overflow-hidden">
      {!embedded && <LessonNavigation target={target} view="reading" courseTitle={materials?.course_title}>
        {!practiceEnabled && <Action tone="subtle" onClick={() => setPanel({key: panelKey, open: !panelOpen})}
          aria-expanded={showPanel}><ListChecks size={16}/>判分面板</Action>}
      </LessonNavigation>}
      {embedded && !practiceEnabled && <div className="flex justify-end border-b px-4 py-1"><Action tone="subtle" onClick={() => setPanel({key: panelKey, open: !panelOpen})}
        aria-expanded={showPanel}><ListChecks size={16}/>判分面板</Action></div>}
      {/* 主体：iframe 与判分面板都限制在本行内，不把壳层撑宽 */}
      <div className="flex min-h-0 min-w-0 flex-1 overflow-hidden">
        {readingSrc ? (
          <iframe ref={frame} key={`${workspace ?? ""}:${subject}:${readerAttempt}`} src={readingSrc} title={lesson?.title ?? "课件"}
            className={clsx("h-full min-w-0 flex-1 border-0", showPanel && "hidden xl:block")}
            onLoad={event => setLoadedFrame(event.currentTarget)} />
        ) : (
          <div className="flex h-full min-w-0 flex-1 flex-col items-center justify-center gap-2 px-6 text-center">
            {error ? <><LearningError text={error}/><Action tone="subtle" onClick={() => setReaderAttempt(value => value + 1)}>重新加载课件</Action></>
              : waitingForMaterials ? <ActionLink href={courseURL(subject, workspace, nodeId, courseView)}>返回课程大纲</ActionLink>
              : !shared && lessons && !lesson ? <ActionLink href={courseURL(subject, workspace, nodeId, courseView)}>返回课程大纲</ActionLink>
              : <p role="status" className="flex items-center gap-2 text-sm"><Loader2 size={16} className="animate-spin"/>正在打开课件…</p>}

          </div>
        )}

        {showPanel && subject && nodeId && <GradingPanel
          key={`${subject}:${nodeId}:${workspace ?? ""}`}
          slug={subject}
          nodeId={nodeId}
          workspace={workspace}
          onClose={() => setPanel({key: panelKey, open: false})}
        />}
      </div>
      {readerError && <div role="status" className="flex items-center gap-3 border-t border-[var(--border)] px-4 py-2 text-sm">
        还没定位到目标课时。可从课件目录打开本课。
        <button className="underline" onClick={() => {setReaderError(false); setLoadedFrame(null); setReaderAttempt(n => n + 1);}}>重新定位</button>
      </div>}
      {restoreError && <p role="status" className="border-t px-4 py-2 text-sm">{restoreError}</p>}
      {shared && subject && lesson && readingConfirmed === lessonKey && (
        <footer className="flex flex-wrap items-center justify-end gap-3 border-t border-[var(--border)] px-4 py-2">
          {readingPositionError && <span role="status" className="text-sm opacity-75">{readingPositionError}</span>}
          {lessonCompleted
            ? <span role="status" className="mr-auto flex items-center gap-2 text-sm text-[var(--link)]"><Check size={16}/>本课已完成</span>
            : checkpoint ? <>
                <span className="mr-auto text-sm opacity-75">完成独立验收后解锁后续课时</span>
                {lesson.has_quiz && !missingLab && <Link className="rounded-xl bg-brand px-4 py-2 text-sm text-white"
                  href={practiceURL({slug: subject, id: lesson.node_id, title: lesson.title, workspace, courseView}, undefined, checkpoint)}>
                  开始独立验收
                </Link>}
              </> : null}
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
