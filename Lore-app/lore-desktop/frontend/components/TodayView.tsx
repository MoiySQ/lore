"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, BookOpen, Library, RotateCcw, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { COURSE_CREATE_URL, courseURL } from "@/lib/courseRoutes";
import { lessonURL, practiceReviewURL } from "@/lib/learning";
import { useWorkspace } from "@/lib/workspace";
import { useRuntime } from "./Runtime";
import { useStudio } from "./CourseStudio";
import { ActionLink, LearningError, LearningPage } from "./LearningUI";

export function TodayView() {
  const {shared, desktop, ai_setup_completed, dismissAISetup} = useRuntime();
  const router = useRouter();
  const {subjects, activeWorkspace} = useWorkspace();
  const {busy, job} = useStudio();
  const [data, setData] = useState<Awaited<ReturnType<typeof api.getToday>>>();
  const [error, setError] = useState("");
  const [requests, setRequests] = useState(0);
  const [dismissing, setDismissing] = useState(false);
  const [setupError, setSetupError] = useState("");
  const [pending, setPending] = useState(true);
  useEffect(() => {
    if (!shared) {
      router.replace("/chat");
      return;
    }
    const controller = new AbortController();
    api.getToday(activeWorkspace, controller.signal)
      .then(result => {
        if (!controller.signal.aborted) {
          setData(result);
          setError("");
        }
      })
      .catch(() => {
        if (!controller.signal.aborted) setError("暂时无法读取学习进度。");
      })
      .finally(() => {if (!controller.signal.aborted) setPending(false);});
    return () => controller.abort();
  }, [activeWorkspace, requests, router, shared, subjects, busy]);

  if (!shared) return null;
  const {course, lesson, model_ready: modelReady} = data ?? {};
  const showSetup = desktop && ai_setup_completed === false && !modelReady && !!data;
  async function dismissSetup() {
    if (!dismissAISetup || dismissing) return;
    setDismissing(true);
    setSetupError("");
    try {
      await dismissAISetup();
    } catch {
      setSetupError("暂时无法保存选择，请重试。");
    } finally {
      setDismissing(false);
    }
  }

  const practice = data?.recommendation?.practice;
  const ready = data?.recommendation?.availability?.state === "ready";
  const courses = data?.courses ?? subjects.filter(subject => subject.status !== "暂停").slice(0, 6);
  const hasJob = busy || job?.ready || (job?.error && (job.id || job.course));
  const sameLesson = job?.course?.target.slug === course?.slug && job?.course?.target.id === lesson?.id;
  const showJob = hasJob && (!job?.ready || !lesson || !sameLesson);
  const blocked = data?.recommendation?.action === "blocked";
  const title = course ? course.name : modelReady ? "开启一门新课" : "从你的学习目标开始";
  const setup = showSetup && <section aria-labelledby="ai-setup-title"
    className={course ? "panel-enter rounded-2xl border bg-[var(--surface-card)] p-4" : "panel-enter"}>
    <h2 id="ai-setup-title" className="flex items-center gap-2 text-sm font-semibold">
      <Sparkles size={course ? 16 : 22} className="shrink-0 text-[var(--link)]" aria-hidden="true"/>
      <span>连接 AI <span className="inline-block">学习助手</span></span>
    </h2>
    <p className="mt-3 max-w-md text-sm leading-6 text-secondary">连接模型后可使用对话、开课和作答评估，费用由接口提供商收取。</p>
    <p className="mt-1 text-sm leading-6 text-muted">暂不启用也可以离线阅读本机课程。</p>
    {setupError && <p role="alert" className="mt-2 text-sm text-danger">{setupError}</p>}
    <div className="mt-4 flex flex-wrap items-center gap-2">
      <ActionLink href="/settings/providers" onNavigate={() => void dismissSetup()} tone={course ? "subtle" : "primary"}
        className={course ? "min-h-9 px-3 py-1.5" : undefined}>配置 AI 接口</ActionLink>
      <button type="button" onClick={() => void dismissSetup()} disabled={dismissing}
        className="min-h-10 rounded-xl px-3 text-sm transition-colors hover:bg-[var(--muted)] disabled:opacity-50">暂不启用</button>
    </div>
  </section>;
  return <LearningPage className="today-shell">
      <header className="mb-6 flex flex-wrap items-center justify-between gap-4">
        <h1 className="text-3xl font-semibold tracking-tight">首页</h1>
        <div className="flex flex-wrap gap-2">
          <ActionLink tone="subtle" href="/courses"><Library size={16} aria-hidden="true"/>打开课程库</ActionLink>
          <ActionLink tone="subtle" href={COURSE_CREATE_URL}><Sparkles size={16} aria-hidden="true"/>AI 开课</ActionLink>
        </div>
      </header>
      <div className="today-grid">
        <section aria-label="继续学习" className="today-focus learning-card relative min-w-0 rounded-2xl border bg-[var(--surface-card)]" aria-busy={pending}>
          {error && <>
            <LearningError text={error}/>
            <button className="mt-2 text-sm underline" onClick={() => {setPending(true); setRequests(n => n + 1);}}>重试</button>
          </>}
          {!data && pending ? <p role="status" className="text-sm text-secondary">正在读取学习进度…</p> :
            showSetup && !course ? setup : data && <>
              <div className="mb-3 flex items-center gap-2 text-sm text-[var(--link)]">
                <BookOpen size={18}/>{course && !lesson ? blocked ? "查看学习路线" : "课程已读完" : "接下来学"}
              </div>
              <h2 className="break-words font-semibold leading-tight tracking-tight">{title}</h2>
              {course ? <>
                <p className="mt-3 break-words text-sm text-secondary">{lesson ? lesson.title : blocked ? data?.recommendation?.reason : `已读完 ${course.node_done} 节课`}</p>
                <div className="mt-5 flex flex-wrap items-center gap-4">
                  {lesson && ready && <ActionLink href={lessonURL({...lesson, slug: course.slug, workspace: activeWorkspace}, practice)}>
                    {practice ? "继续上次作答" : lesson.status === "学习中" ? "继续上次学习" : "开始下一节"}<ArrowRight size={16}/>
                  </ActionLink>}
                  <ActionLink tone={lesson && ready ? "subtle" : "primary"} href={courseURL(course.slug, activeWorkspace)}>查看课程路线</ActionLink>
                </div>
              </> : <>
                <p className="mt-3 max-w-md text-sm leading-6 text-secondary">{modelReady ? "描述想完成的任务，再选择要生成的课时。" : "连接模型后，可以按自己的目标生成课程。"}</p>
                <ActionLink href={modelReady ? COURSE_CREATE_URL : "/settings/providers"} className="mt-5">
                  {modelReady ? "选择学习方向" : "连接模型"}<ArrowRight size={16}/>
                </ActionLink>
              </>}
            </>}
        </section>
        <aside aria-label="学习概览" className="grid min-w-0 content-start gap-4">
          <section aria-labelledby="today-progress" className="rounded-2xl border bg-[var(--surface-card)] p-4">
            <h2 id="today-progress" className="mb-3 text-sm font-semibold">学习进度</h2>
            <dl className="grid grid-cols-2 divide-x divide-[var(--border)]">
              <div className="pr-3">
                <dt className="flex items-center gap-1.5 text-xs opacity-75"><BookOpen size={14} aria-hidden="true"/>已读课时</dt>
                <dd className="mt-1 text-2xl font-semibold tabular-nums">{data?.lessons_read ?? "—"}</dd>
              </div>
              <div className="pl-3">
                <dt className="flex items-center gap-1.5 text-xs opacity-75"><RotateCcw size={14} aria-hidden="true"/>待复习</dt>
                <dd className="mt-1 text-2xl font-semibold tabular-nums">
                  {data?.next_review ? <Link className="text-[var(--link)] hover:underline" aria-label={`复习 ${data.review_due} 题`}
                    href={practiceReviewURL(data.next_review)}>{data.review_due}</Link> : data ? 0 : "—"}
                </dd>
              </div>
            </dl>
          </section>
          {course && setup}
          {showJob && <Link href={job?.ready && job.course ? lessonURL(job.course.target) : COURSE_CREATE_URL}
            className="flex items-center gap-3 rounded-2xl border bg-[var(--surface-card)] p-4 transition-colors hover:border-brand/50">
            <Sparkles size={17} className="shrink-0 text-[var(--link)]" aria-hidden="true"/>
            <span className="min-w-0 flex-1">
              <span className="block text-sm font-semibold">{job?.ready ? "打开课件" : "查看开课任务"}</span>
              <span className="mt-1 block break-words text-xs opacity-75">{job?.stage}</span>
            </span>
            <ArrowRight size={16} className="shrink-0 opacity-55" aria-hidden="true"/>
          </Link>}
        </aside>
      </div>
      <section aria-labelledby="home-courses-title" className="mt-7">
        <div className="mb-3 flex items-center justify-between gap-3">
          <h2 id="home-courses-title" className="text-lg font-semibold">近期课程</h2>
          <Link href="/courses" className="inline-flex min-h-9 items-center gap-2 text-sm text-[var(--link)] hover:underline">
            查看全部<ArrowRight size={15} aria-hidden="true"/>
          </Link>
        </div>
        {courses.length ? <ul className="divide-y rounded-2xl border bg-[var(--surface-card)]">
          {courses.map(item => <li key={item.slug}>
            <Link href={courseURL(item.slug, activeWorkspace)} className="home-course-row">
              <BookOpen size={18} aria-hidden="true" className="text-[var(--link)]"/>
              <span className="min-w-0">
                <span className="block break-words font-medium">{item.name}</span>
                {item.goal && <span className="mt-1 line-clamp-1 text-sm text-secondary">{item.goal}</span>}
              </span>
              <span className="min-w-0 text-sm">
                <span className="block tabular-nums">已完成 {item.node_done}/{item.node_total} 节</span>
                {item.node_total > 0 && <progress className="course-progress mt-1" value={item.node_done}
                  max={item.node_total} aria-label={`${item.name}学习进度`}/>}
              </span>
              <ArrowRight size={16} aria-hidden="true" className="opacity-60"/>
            </Link>
          </li>)}
        </ul> : data && <p className="rounded-2xl border px-4 py-5 text-sm opacity-75">课程准备好后会出现在这里。</p>}
      </section>
  </LearningPage>;
}
