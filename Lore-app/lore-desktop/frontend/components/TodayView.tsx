"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowUpRight, CheckCircle2, GraduationCap, MessagesSquare, NotebookPen, Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { COURSE_CREATE_URL, COURSE_TASK_URL, courseURL } from "@/lib/courseRoutes";
import { lessonURL, practiceReviewURL } from "@/lib/learning";
import { useWorkspace } from "@/lib/workspace";
import { useRuntime } from "./Runtime";
import { useStudio } from "./CourseStudio";
import { ActionLink, LearningError, LearningPage } from "./LearningUI";

const shortcuts = [
  {href: COURSE_CREATE_URL, name: "设计一门课", hint: "从目标生成分步学习路线", icon: Sparkles},
  {href: "/chat", name: "向 AI 提问", hint: "用例子理解陌生的概念", icon: MessagesSquare},
  {href: "/misconceptions", name: "整理概念", hint: "记录疑问、答案和易错点", icon: NotebookPen},
];

function LocalDate() {
  const [date, setDate] = useState("");
  useEffect(() => {
    const format = new Intl.DateTimeFormat("zh-CN", {month: "long", day: "numeric", weekday: "long"});
    const update = () => setDate(format.format(new Date()));
    update();
    const timer = window.setInterval(update, 60_000);
    return () => window.clearInterval(timer);
  }, []);
  return <span className="home-date">{date}</span>;
}

export function TodayView() {
  const {shared, desktop, ai_setup_completed, dismissAISetup} = useRuntime();
  const router = useRouter();
  const {subjects, subjectsLoaded, subjectsError, activeWorkspace} = useWorkspace();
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
  const starting = !!data && !course && !courses.length && !subjects.length;
  const hasJob = busy || job?.ready || (job?.error && (job.id || job.course));
  const sameLesson = job?.course?.target.slug === course?.slug && job?.course?.target.id === lesson?.id;
  const showJob = hasJob && (!job?.ready || !lesson || !sameLesson);
  const blocked = data?.recommendation?.action === "blocked";
  const title = course ? course.name : modelReady ? "开启一门新课" : "从你的学习目标开始";
  const setup = showSetup && <section aria-labelledby="ai-setup-title"
    className={course ? "panel-enter rounded-2xl border bg-[var(--surface-card)] p-4" : "panel-enter"}>
    <h2 id="ai-setup-title" className="flex items-center gap-2 text-sm font-semibold">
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
      <header className="home-header mb-6 flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 aria-label="首页" className="desk-title">今日学习</h1>
          <LocalDate/>
        </div>
        {data && !(showSetup && starting) && <div className="flex flex-wrap gap-2">
          <ActionLink tone="subtle" href="/courses">打开课程库</ActionLink>
          {!starting && <ActionLink href={COURSE_CREATE_URL}>AI 开课</ActionLink>}
        </div>}
      </header>
      <div className="today-grid">
        <section aria-label="继续学习" className="today-focus relative min-w-0 overflow-hidden" aria-busy={pending}>
          <div className="today-focus-content relative z-10">
          {error && <>
            <LearningError text={error}/>
            <button className="mt-2 text-sm underline" onClick={() => {setPending(true); setRequests(n => n + 1);}}>重试</button>
          </>}
          {!data && pending ? <p role="status" className="text-sm text-secondary">正在读取学习进度…</p> :
            showSetup && !course ? setup : data && <>
              <div className="home-focus-label mb-3 flex items-center gap-2 text-sm text-[var(--link)]">
                {course && !lesson ? blocked ? "查看学习路线" : "课程已读完" : "接下来学"}
              </div>
              <h2 className="break-words font-semibold leading-tight tracking-tight">{title}</h2>
              {course ? <>
                <p className="mt-3 break-words text-sm text-secondary">{lesson ? lesson.title : blocked ? data?.recommendation?.reason : `已读完 ${course.node_done} 节课`}</p>
                {lesson && <div className="mt-4 flex flex-wrap items-center gap-3 text-xs text-secondary">
                  <span className="home-status-dot"><span />{!ready ? "待准备" : lesson.status === "学习中" ? "正在进行" : "已准备好"}</span>
                  {course.node_total > 0 && <span>{course.node_done} / {course.node_total} 节完成</span>}
                </div>}
                {course.node_total > 0 && <progress className="course-progress home-focus-progress mt-3" value={course.node_done}
                  max={course.node_total} aria-label={`${course.name}学习进度`}/>}
                <div className="mt-5 flex flex-wrap items-center gap-4">
                  {lesson && ready && <ActionLink href={lessonURL({...lesson, slug: course.slug, workspace: activeWorkspace}, practice)}>
                    {practice ? "继续上次作答" : lesson.status === "学习中" ? "继续上次学习" : "开始下一节"}
                  </ActionLink>}
                  <ActionLink tone={lesson && ready ? "subtle" : "primary"} href={courseURL(course.slug, activeWorkspace)}>查看课程路线</ActionLink>
                </div>
              </> : <>
                <p className="mt-3 max-w-md text-sm leading-6 text-secondary">{modelReady ? "描述想完成的任务，再选择要生成的课时。" : "连接模型后，可以按自己的目标生成课程。"}</p>
                <ActionLink href={modelReady ? COURSE_CREATE_URL : "/settings/providers"} className="mt-5">
                  {modelReady ? "选择学习方向" : "连接模型"}
                </ActionLink>
              </>}
            </>}
          </div>
        </section>
        <aside aria-label="学习概览" className="today-side min-w-0">
          {!starting && <div className="workspace-metrics">
            <div><GraduationCap aria-hidden="true"/><span>我的课程</span><strong>{subjectsLoaded && !subjectsError ? subjects.length : "—"}<small> 门</small></strong></div>
            <div><CheckCircle2 aria-hidden="true"/><span>累计已读</span><strong>{data?.lessons_read ?? "—"}<small> 节</small></strong></div>
            <div><NotebookPen aria-hidden="true"/><span>待复习</span><strong>{data?.next_review ? <Link href={practiceReviewURL(data.next_review)} aria-label={`复习 ${data.review_due} 题`}>{data.review_due}<small> 题</small></Link> : <>{data ? data.review_due ?? 0 : "—"}<small> 题</small></>}</strong></div>
          </div>}
          <div className="home-actions grid min-w-0 content-start gap-4">
            {starting && <ol className="home-steps" aria-label="首次使用步骤">
              <li><span>1</span><div><strong>{modelReady ? "模型已连接" : "连接模型"}</strong><small className="mt-1 block text-secondary">启用对话和开课</small></div></li>
              <li><span>2</span><div><strong>写下学习目标</strong><small className="mt-1 block text-secondary">按你的节奏安排课程</small></div></li>
              <li><span>3</span><div><strong>开始第一课</strong><small className="mt-1 block text-secondary">课程会保存学习进度</small></div></li>
            </ol>}
            {course && setup}
            {showJob && <Link href={job?.ready && job.course ? lessonURL(job.course.target) : COURSE_TASK_URL}
              className="flex items-center gap-3 rounded-2xl border bg-[var(--surface-card)] p-4 transition-colors hover:border-brand/50">
              <span className="min-w-0 flex-1">
                <span className="block text-sm font-semibold">{job?.ready ? "打开课件" : "查看开课任务"}</span>
                <span className="mt-1 block break-words text-xs opacity-75">{job?.stage}</span>
              </span>
            </Link>}
            {!starting && <div className="home-action-list">
              {shortcuts.map(({href, name, hint, icon: Icon}) => <Link key={href} href={href}>
                <Icon size={19} aria-hidden="true"/><span><strong>{name}</strong><small>{hint}</small></span><ArrowUpRight size={15} aria-hidden="true"/>
              </Link>)}
            </div>}
          </div>
        </aside>
      </div>
      {!!courses.length && <section aria-labelledby="home-courses-title" className="mt-8">
        <div className="mb-3 flex items-center justify-between gap-3">
          <h2 id="home-courses-title" className="text-lg font-semibold">近期课程</h2>
          <Link href="/courses" className="inline-flex min-h-9 items-center gap-2 text-sm text-[var(--link)] hover:underline">
            查看全部
          </Link>
        </div>
        <ul className="home-course-list divide-y rounded-2xl border bg-[var(--surface-card)]">
          {courses.map(item => <li key={item.slug}>
            <Link href={courseURL(item.slug, activeWorkspace)} className="home-course-row">
              <span className="min-w-0">
                <span className="block break-words font-medium">{item.name}</span>
                {item.goal && <span className="mt-1 line-clamp-1 text-sm text-secondary">{item.goal}</span>}
              </span>
              <span className="min-w-0 text-sm text-secondary">
                <span className="block tabular-nums">已完成 {item.node_done}/{item.node_total} 节</span>
                {item.node_total > 0 && <progress className="course-progress mt-1" value={item.node_done}
                  max={item.node_total} aria-label={`${item.name}学习进度`}/>}
              </span>
            </Link>
          </li>)}
        </ul>
      </section>}
  </LearningPage>;
}
