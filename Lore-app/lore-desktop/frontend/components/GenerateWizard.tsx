"use client";

import { courseURL } from "@/lib/courseRoutes";

import { useEffect, useState } from "react";
import Link from "next/link";
import * as Toggle from "@radix-ui/react-toggle-group";
import { ArrowRight, BookOpen, Loader2, WandSparkles } from "lucide-react";
import { lessonURL } from "@/lib/learning";
import { Action, ActionLink, LearningError } from "./LearningUI";
import { useStudio } from "./CourseStudio";
import { useWorkspace } from "@/lib/workspace";
import { api } from "@/lib/api";
import { effectiveActiveOf, modelVariant } from "./ModelSelector";
import type { ActiveProvider, AppSettings } from "@/lib/types";

const topics = [
  {name: "Python 自动化", goal: "用 Python 批量整理电脑里的文件"},
  {name: "数据分析", goal: "用表格把销售数据做成可读的图表"},
  {name: "旅行英语", goal: "用英语独立完成问路、点餐和入住"},
  {name: "AI 帮我选", goal: "请你选一门适合新手、能解决日常问题的实用短课"},
];

const levelHelp: Record<string, string> = {
  自动判断: "根据目标里写明的经验安排。没提供经验时按入门处理。",
  零基础: "从环境安装、运行验证和第一个例子开始。适用于第一次接触这门课。",
  有基础: "先用小任务确认起点，再从应用开始。可在目标里补充会什么、已经装好哪些工具。",
};

export function GenerateWizard() {
  const {job, busy, start, reset, retry, cancel, draft, setDraft, persistentJobs} = useStudio();
  const {setActiveWorkspace} = useWorkspace();
  const {goal, level, webSearch, allLessons} = draft;
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [settingsError, setSettingsError] = useState(false);
  const [retryModel, setRetryModel] = useState<{id?: string; model: ActiveProvider}>();
  const [attempt, setAttempt] = useState(0);
  const [hydrated, setHydrated] = useState(false);

  useEffect(() => {
    setHydrated(true);
    const controller = new AbortController();
    api.getSettings(controller.signal).then(settings => {
      if (controller.signal.aborted) return;
      setSettings(settings);
    }).catch(() => { if (!controller.signal.aborted) setSettingsError(true); });
    return () => controller.abort();
  }, [attempt]);

  const course = job?.course;
  const models = (settings?.providers ?? []).filter(provider => provider.enabled !== false && provider.has_key)
    .flatMap(provider => provider.models.filter(model => model.enabled !== false).map(model => ({
      label: `${provider.name} / ${model.display_name || model.name}`,
      active: {provider_id: provider.id, model: model.name, reasoning_variant: modelVariant(model)},
    })));
  const defaultModel = effectiveActiveOf(settings, null);
  const modelIndex = (active?: ActiveProvider | null) => models.findIndex(option =>
    option.active.provider_id === active?.provider_id && option.active.model === active?.model);
  const selectedModel = modelIndex(draft.model) >= 0 ? draft.model : modelIndex(defaultModel) >= 0
    ? defaultModel : persistentJobs ? models[0]?.active : null;
  const jobModel = retryModel?.id === job?.id ? retryModel?.model : undefined;
  // Unbound retries use the service default, independently of the new course draft.
  const displayModel = jobModel ?? job?.model ?? defaultModel;
  const modelPlaceholder = settingsError ? "模型读取失败" : !settings ? "正在读取模型…"
    : models.length ? "请选择可用模型" : "暂无可用模型";
  const modelPicker = (label: string, model: ActiveProvider | null | undefined, onChange: (model: ActiveProvider) => void) =>
    <label className="block min-w-0 max-w-full text-sm font-medium">
      {label}
      <select value={modelIndex(model)} title={models[modelIndex(model)]?.label} onChange={event => {
        const option = models[Number(event.target.value)];
        if (option) onChange(option.active);
      }} disabled={!models.length} className="mt-2 block w-full truncate rounded-lg border bg-[var(--surface-subtle)] px-3 py-2 text-sm">
        {modelIndex(model) < 0 && <option value={-1} disabled>{modelPlaceholder}</option>}
        {models.map((option, index) => <option key={`${option.active.provider_id}/${option.active.model}`} value={index}>
          {option.label}
        </option>)}
      </select>
    </label>;
  const batch = !!job?.all_lessons;
  const lessonCount = course?.lessons.length ?? 0;
  const lessonsDone = job?.completed_lessons ?? 0;
  const phases = job?.kind === "lesson" ? ["讲解与示例", "随堂练习", "交付检查"]
    : ["课程设计", "首课讲解", "随堂练习", "交付检查"];
  const completed = job?.ready ? phases.length : Math.min(job?.milestone ?? (course ? 1 : 0), phases.length - 1);
  const activePhase = job?.status === "running" ? completed : -1;
  const openLesson = () => {
    if (course) setActiveWorkspace(course.target.workspace);
  };

  return <div className="flex w-full min-w-0 flex-1 flex-col" data-hydrated={hydrated}>
    {job && <section aria-labelledby="course-job-title" className={`rounded-2xl border bg-[var(--surface-card)] p-5 ${busy ? "flex-1" : "mb-5"}`}>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="course-job-title" className="break-words text-lg font-semibold">{course?.name || "开课任务"}</h2>
          <p role="status" className="mt-1 flex items-center gap-2 text-sm">
            {busy && <Loader2 size={15} className="animate-spin text-[var(--link)]" aria-hidden="true"/>}
            {job.stage}
          </p>
          {job.goal && <p className="mt-2 break-words text-sm opacity-75">{job.goal}{job.level && <span className="ml-2">· {job.level}</span>}</p>}
        </div>
        {!busy && <button type="button" onClick={reset}
          className="min-h-9 rounded-lg px-3 text-sm transition-colors hover:bg-[var(--muted)]">收起任务</button>}
      </div>
      {batch ? <div className="my-4">
        <p id="course-job-progress-label" className="mb-2 text-sm">
          {lessonCount ? `已完成 ${lessonsDone}/${lessonCount} 节` : "正在设计课程路线"}
        </p>
        <progress className="course-progress" aria-labelledby="course-job-progress-label"
          value={lessonCount ? lessonsDone : undefined} max={lessonCount || 1}/>
      </div> : <div className="my-4">
        <div className="mb-2 flex justify-between gap-2 text-xs">
          <span id="course-job-progress-label">生成进度</span>
          <span className="tabular-nums">已完成 {completed}/{phases.length} 步</span>
        </div>
        <progress className="course-progress" aria-labelledby="course-job-progress-label" value={completed} max={phases.length}/>
        <ol className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-flow-col sm:auto-cols-fr">
          {phases.map((phase, index) => <li key={phase} aria-current={index === activePhase ? "step" : undefined}
            className={`rounded-lg border px-2 py-2 ${index === activePhase ? "border-brand/40 bg-brand/10 text-[var(--link)]" : ""}`}>
            <span className="font-medium">{phase}</span>
            <span className="mt-1 block opacity-75">{index < completed ? "已完成" : index === activePhase ? "进行中" : "待完成"}</span>
          </li>)}
        </ol>
      </div>}
      <LearningError text={job.error}/>
      {course && <details className="my-4 rounded-xl border px-3 py-2">
        <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">课程设计 · {course.lessons.length} 节</summary>
        <ol className="max-h-72 list-decimal space-y-2 overflow-y-auto pb-2 pl-6 text-sm">
          {(course.outline ?? course.lessons.map((title, index) => ({id: String(index), title, objective: ""}))).map(node =>
            <li key={node.id} className="break-words pl-1">
              <span className="font-medium">{node.title}</span>
              {node.objective && <p className="mt-0.5 opacity-75">{node.objective}</p>}
            </li>)}
        </ol>
      </details>}
      <div className="mt-3 flex flex-wrap items-center gap-3">
        {(job.status === "queued" || job.status === "running") &&
          <Action tone="subtle" onClick={() => void cancel()}>停止生成</Action>}
        {course && (job.ready || lessonsDone > 0) && <ActionLink onClick={openLesson} href={lessonURL(course.target)}>
          <BookOpen size={17} aria-hidden="true"/>{job.kind === "lesson" ? "打开课件" : "开始第一课"}
        </ActionLink>}
        {!busy && (job.status === "failed" || job.status === "cancelled") && <>
          {persistentJobs && models.length > 0 && modelPicker("继续生成的模型", displayModel,
            model => setRetryModel({id: job.id, model}))}
          <Action tone="subtle" disabled={persistentJobs && modelIndex(displayModel) < 0}
            onClick={() => void retry(undefined, jobModel)}>
            {job.kind === "lesson" ? "继续准备课件" : batch && course ? "继续生成剩余课时" : course ? "重试第一课" : "重试开课"}
          </Action>
        </>}
        {course && (job.ready || lessonsDone > 0) && <Link onClick={openLesson} href={courseURL(course.target.slug, course.target.workspace)}
          className="text-sm text-[var(--link)] hover:underline">查看课程路线 <span aria-hidden="true">→</span></Link>}
      </div>
    </section>}

    {!busy && <form className="learning-card flex flex-1 flex-col rounded-2xl border bg-[var(--surface-card)]"
      onSubmit={event => {event.preventDefault(); if (selectedModel) void start(selectedModel);}}>
      <div className="flex min-w-0 flex-1 flex-col" inert={!hydrated}>
        <h2 className="text-xl font-semibold">想学会做什么？</h2>
        <p className="course-create-hint mb-4 mt-1 text-sm leading-6 text-secondary">写下想完成的任务，选择生成范围。</p>
        {settings && !selectedModel && <div role="status" className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-[var(--surface-subtle)] p-3 text-sm">
          <span>连接并启用模型后，即可生成课程。</span>
          <ActionLink tone="subtle" href="/settings/providers">模型设置</ActionLink>
        </div>}
        {settingsError && <div role="alert" className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border bg-amber-500/10 p-3 text-sm">
          <span>暂时无法读取模型状态。</span>
          <Action tone="subtle" onClick={() => {setSettingsError(false);setAttempt(n => n + 1);}}>重新检查</Action>
        </div>}
        <div className="course-create-grid">
        <div className="course-goal-group flex min-w-0 flex-col">
        <label className="flex flex-1 flex-col">
          <span className="mb-2 block text-sm font-medium">学习目标</span>
          <textarea className="course-goal-input min-h-24 w-full resize-y rounded-xl border bg-[var(--surface-subtle)] p-3 text-sm leading-6"
            rows={3} maxLength={600} placeholder="例如，我想看懂机器学习里的矩阵运算"
            value={goal} onChange={event => {
              const goal = event.target.value;
              setDraft(current => ({...current, goal}));
            }}/>
        </label>
        <div className="mt-3 flex flex-wrap gap-2" aria-label="学习目标示例">
          {topics.map(topic => <button type="button" key={topic.name} aria-pressed={goal === topic.goal}
            onClick={() => setDraft(current => ({...current, goal: topic.goal}))}
            className="min-h-8 rounded-lg border px-2.5 text-xs transition-colors hover:bg-[var(--muted)] aria-pressed:border-brand aria-pressed:bg-brand/10 aria-pressed:text-[var(--link)]">
            {topic.name}
          </button>)}
        </div>
        </div>
        <div className="course-create-options">
        {persistentJobs && <>
          {modelPicker("课程生成模型", selectedModel, model => setDraft(current => ({...current, model})))}
          <label className="block text-sm font-medium">
            生成范围
            <select value={allLessons ? "all" : "first"} onChange={event => {
              const allLessons = event.target.value === "all";
              setDraft(current => ({...current, allLessons}));
            }}
              className="mt-2 block w-full rounded-lg border bg-[var(--surface-subtle)] px-3 py-2 text-sm">
              <option value="first">大纲和第一课</option>
              <option value="all">大纲和全部课时</option>
            </select>
          </label>
        </>}
        <label className="flex w-fit items-start gap-2.5 rounded-lg text-sm">
          <input type="checkbox" checked={webSearch} onChange={event => {
            const webSearch = event.target.checked;
            setDraft(current => ({...current, webSearch}));
          }}
            className="mt-1 size-4 shrink-0 accent-brand" aria-describedby="course-search-description"/>
          <span>
            <span className="font-medium">联网查资料</span>
            <span id="course-search-description" className="mt-0.5 block text-xs leading-5 text-secondary">
              使用学习目标生成搜索词并发送给搜索服务，查不到资料时继续生成。
            </span>
          </span>
        </label>
        <details className="min-w-0 self-start rounded-xl border bg-surface-card px-3">
          <summary className="min-h-10 cursor-pointer content-center rounded-lg text-sm font-medium hover:text-[var(--link)]">
            高级设置 <span className="ml-1 inline-block text-xs font-normal text-secondary">当前基础 · {level}</span>
          </summary>
          <Toggle.Root aria-label="当前基础" aria-describedby="course-level-description" type="single" value={level} onValueChange={value => value && setDraft(current => ({...current, level: value}))}
            className="flex flex-wrap rounded-xl bg-[var(--muted)] p-1">
            {["自动判断", "零基础", "有基础"].map(item => <Toggle.Item type="button" key={item} value={item}
              className="flex-1 whitespace-nowrap rounded-lg px-2 py-2 text-xs hover:text-[var(--link)] data-[state=on]:bg-[var(--surface-card)] data-[state=on]:text-[var(--link)] data-[state=on]:shadow-sm">{item}</Toggle.Item>)}
          </Toggle.Root>
          <p id="course-level-description" className="my-2 max-w-xs text-xs leading-5 text-secondary">{levelHelp[level]}</p>
        </details>
          <Action type="submit" className="course-create-submit" disabled={!goal.trim() || !selectedModel}>
            <WandSparkles size={16} aria-hidden="true"/>{allLessons && persistentJobs ? "生成全部课时" : "生成我的课程"}<ArrowRight size={15} aria-hidden="true"/>
          </Action>
        </div>
        </div>
      </div>
    </form>}
  </div>;
}
