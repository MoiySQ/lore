"use client";

import { COURSE_CREATE_URL, COURSE_TASK_URL, courseURL } from "@/lib/courseRoutes";
import { useEffect, useRef, useState, useSyncExternalStore, type ReactNode } from "react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { ArrowUp, BookOpen, ChartNoAxesCombined, Check, ClipboardList, CodeXml, Languages, Loader2, RotateCw, Sparkles, WandSparkles, SlidersHorizontal, Activity, MessageCircle, Globe } from "lucide-react";
import { lessonURL } from "@/lib/learning";
import { ContractDetails, CourseDesignDetails, DomainDetails } from "./CourseDesignDetails";
import { CourseJobHistory } from "./CourseJobHistory";
import { Action, ActionLink, LearningError } from "./LearningUI";
import { useStudio } from "./CourseStudio";
import { useWorkspace } from "@/lib/workspace";
import { api } from "@/lib/api";
import { effectiveActiveOf, modelVariant } from "./ModelSelector";
import type { ActiveProvider, AppSettings } from "@/lib/types";

const topics = [
  {icon: CodeXml, name: "Python 自动化", goal: "用 Python 批量整理电脑里的文件"},
  {icon: ChartNoAxesCombined, name: "数据分析", goal: "用表格把销售数据做成可读的图表"},
  {icon: Languages, name: "旅行英语", goal: "用英语独立完成问路、点餐和入住"},
  {icon: Sparkles, name: "AI 帮我选", goal: "请你选一门适合新手、能解决日常问题的实用短课"},
];

export function GenerateWizard() {
  const {job, busy, retry, draft, setDraft, persistentJobs} = useStudio();
  const showTask = useSearchParams().get("view") === "task";
  const navigation = useRef<HTMLElement>(null);
  useEffect(() => {
    if (showTask) navigation.current?.scrollIntoView({block: "nearest"});
  }, [showTask]);
  const [settings, setSettings] = useState<AppSettings | null>(null);
  const [settingsError, setSettingsError] = useState(false);
  const [retryModel, setRetryModel] = useState<{id?: string; model: ActiveProvider}>();
  const [retryBudget, setRetryBudget] = useState<{id?: string; value: string}>();
  const [attempt, setAttempt] = useState(0);
  const hydrated = useSyncExternalStore(() => () => {}, () => true, () => false);

  useEffect(() => {
    const controller = new AbortController();
    api.getSettings(controller.signal).then(settings => {
      if (controller.signal.aborted) return;
      setSettings(settings);
    }).catch(() => { if (!controller.signal.aborted) setSettingsError(true); });
    return () => controller.abort();
  }, [attempt]);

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
  const currentRetryBudget = retryBudget?.id === job?.id ? retryBudget : undefined;
  const jobBudget = currentRetryBudget?.value ?? job?.budget_usd?.toString() ?? "";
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
      }} disabled={!models.length}>
        {modelIndex(model) < 0 && <option value={-1} disabled>{modelPlaceholder}</option>}
        {models.map((option, index) => <option key={`${option.active.provider_id}/${option.active.model}`} value={index}>
          {option.label}
        </option>)}
      </select>
    </label>;
  const modelNotice = settingsError ? <div role="alert" className="course-notice bg-amber-500/10">
    <span>暂时无法读取模型状态。</span>
    <Action tone="subtle" onClick={() => {setSettingsError(false);setAttempt(n => n + 1);}}>重新检查</Action>
  </div> : settings && !selectedModel ? <div role="status" className="course-notice bg-[var(--surface-subtle)]">
    <span>连接并启用模型后，即可生成课程。</span>
    <ActionLink tone="subtle" href="/settings/providers">模型设置</ActionLink>
  </div> : null;
  const canRetry = !busy && (job?.status === "failed" || job?.status === "cancelled" ||
    (!persistentJobs && job?.course && job.error));
  const taskStatus = busy ? "生成中" : job?.ready ? "已完成" : job?.status === "cancelled" ? "已停止"
    : job?.error || job?.status === "failed" ? "需处理" : "";

  return <div data-hydrated={hydrated}>
    <nav ref={navigation} aria-label="AI 开课导航" className="course-studio-nav">
      <Link href={COURSE_CREATE_URL} aria-current={!showTask ? "page" : undefined}>
        <WandSparkles size={17} aria-hidden="true"/>课程设计助手
      </Link>
      <Link href={COURSE_TASK_URL} aria-current={showTask ? "page" : undefined}>
        <ClipboardList size={17} aria-hidden="true"/>开课任务
        {taskStatus && <span aria-hidden="true">{taskStatus}</span>}
      </Link>
    </nav>
    {showTask ? <>
      <CourseTask hasModelNotice={!!canRetry && !!modelNotice}>
        {canRetry && job && <>
          {modelNotice}
          <div className="course-retry">
            {persistentJobs && modelPicker("继续生成的模型", displayModel, model => setRetryModel({id: job.id, model}))}
            {persistentJobs && job.budget_usd != null && <label className="text-sm">
              继续预算（美元）
              <input type="number" min="0.01" max="1000" step="0.01" value={jobBudget}
                onChange={event => setRetryBudget({id: job.id, value: event.target.value})}
                className="ml-2 w-24 rounded border bg-transparent px-2 py-1"/>
            </label>}
            <Action disabled={persistentJobs && modelIndex(displayModel) < 0} onClick={() => {
              const budget = jobBudget ? Number(jobBudget) : undefined;
              void retry(undefined, jobModel, Number.isFinite(budget) && budget! > 0 ? budget : undefined);
            }}>
              <RotateCw size={15} aria-hidden="true"/>
              {job.kind === "lesson" ? "继续准备课件" : job.all_lessons && job.course ? "继续生成剩余课时"
                : job.course ? "继续生成第一课" : "继续规划大纲"}
            </Action>
          </div>
        </>}
      </CourseTask>
      <div className="course-panel course-task-history">
        <CourseJobHistory slug={job?.course?.target.slug}/>
      </div>
    </> : <CourseAssistant selectedModel={selectedModel} modelNotice={modelNotice} hydrated={hydrated}
      modelField={persistentJobs && modelPicker("课程生成模型", selectedModel, model => setDraft(current => ({...current, model})))}/>}
  </div>;
}

function CourseTask({children, hasModelNotice}: {children: ReactNode; hasModelNotice: boolean}) {
  const {job, busy, reset, cancel} = useStudio();
  const {setActiveWorkspace} = useWorkspace();
  if (!job) return <section className="course-panel course-task-empty" aria-labelledby="empty-task-title">
    <ClipboardList aria-hidden="true"/>
    <h2 id="empty-task-title" className="text-base font-semibold">暂无开课任务</h2>
    <p className="mt-1 mb-3 text-sm text-secondary">确认课程需求后，可以在这里查看生成进度和课程大纲。</p>
    <ActionLink href={COURSE_CREATE_URL}><WandSparkles size={16} aria-hidden="true"/>去设计课程</ActionLink>
  </section>;
  const {course, metrics} = job;
  const lessonTitles = new Map(course?.outline?.map(node => [node.id, node.title]));
  const contract = course?.contract ?? metrics?.contract;
  const batch = !!job.all_lessons;
  const lessonCount = course?.lessons.length ?? 0;
  const lessonsDone = job?.completed_lessons ?? 0;
  const phases = job.kind === "lesson" ? ["练习与验收任务", "讲解与示例", "交付检查"]
    : ["课程设计", "练习与验收任务", "讲解与示例", "交付检查"];
  const completed = job.ready ? phases.length : Math.min(job.milestone ?? (course ? 1 : 0), phases.length - 1);
  const activePhase = job.status === "running" ? completed : -1;
  const openLesson = () => {
    if (course) setActiveWorkspace(course.target.workspace);
  };

  return <section aria-labelledby="course-job-title" className="course-panel course-task">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="min-w-0">
          <h2 id="course-job-title" className="break-words text-base font-semibold">{course?.name || contract?.subject || (job.kind === "lesson" ? "准备课件" : "生成课程")}</h2>
          <p role="status" className="mt-1 flex items-center gap-2 text-sm font-medium text-[var(--link)]">
            {busy && <Loader2 size={15} className="shrink-0 animate-spin text-[var(--link)]" aria-hidden="true"/>}
            {job.stage}
          </p>
          {job.goal && <p className="mt-1 break-words text-sm opacity-75">{job.goal}{job.level && <span className="ml-2">· {job.level}</span>}</p>}
        </div>
        {!busy && <button type="button" onClick={reset}
          className="min-h-9 rounded-lg px-3 text-sm transition-colors hover:bg-[var(--muted)]">收起任务</button>}
      </div>
      {batch ? <div className="my-3">
        <p id="course-job-progress-label" className="mb-2 text-sm">
          {lessonCount ? `已完成 ${lessonsDone}/${lessonCount} 节` : "正在设计课程路线"}
        </p>
        <progress className="course-progress" aria-labelledby="course-job-progress-label"
          value={lessonCount ? lessonsDone : undefined} max={lessonCount || 1}/>
      </div> : <div className="my-3">
        <div className="mb-2 flex justify-between gap-2 text-xs">
          <span id="course-job-progress-label">生成进度</span>
          <span className="tabular-nums">已完成 {completed}/{phases.length} 步</span>
        </div>
        <progress className="course-progress" aria-labelledby="course-job-progress-label" value={completed} max={phases.length}/>
        <ol className="course-phases">
          {phases.map((phase, index) => <li key={phase} aria-current={index === activePhase ? "step" : undefined}
            data-complete={index < completed}>
            <span aria-hidden="true">{index < completed ? <Check size={14}/> : index + 1}</span>
            <div>{phase}<span className="sr-only">{index < completed ? "已完成" : index === activePhase ? "进行中" : "待完成"}</span></div>
          </li>)}
        </ol>
      </div>}
      <LearningError text={job.error} modelSettings={hasModelNotice ? false : undefined}/>
      {children}
      <div className="my-3 flex flex-wrap items-center gap-2 empty:hidden">
        {job.error && !job.id && !course && <ActionLink href={COURSE_CREATE_URL} tone="subtle">返回课程设计助手</ActionLink>}
        {(job.status === "queued" || job.status === "running") &&
          <Action tone="subtle" onClick={() => void cancel()}>停止生成</Action>}
        {course && (job.ready || lessonsDone > 0) && <>
          <ActionLink onClick={openLesson} href={lessonURL(course.target)}>
            <BookOpen size={17} aria-hidden="true"/>{job.kind === "lesson" ? "打开课件" : "开始第一课"}
          </ActionLink>
          <Link onClick={openLesson} href={courseURL(course.target.slug, course.target.workspace)}
            className="text-sm text-[var(--link)] hover:underline">查看课程路线 <span aria-hidden="true">→</span></Link>
        </>}
      </div>
      {course?.purpose && <p className="mb-2 text-sm leading-5">{course.purpose}</p>}
      {metrics && <section className="job-telemetry" aria-label="实时生成统计">
        <h3><Activity size={16}/>生成统计</h3>
        <div className="job-metrics">
          {[
            ["模型请求", metrics.requests ?? 0],
            ["对象缓存命中", metrics.hits ?? 0],
            ["前缀缓存 token", metrics.prompt_cache_hit_tokens ?? 0],
            ["累计耗时", `${Math.round(metrics.seconds ?? 0)} 秒`],
            ["估算费用", metrics.pricing_status === "token_only" || metrics.estimated_cost_usd == null
              ? "仅 token 统计" : `$${metrics.estimated_cost_usd.toFixed(4)}`],
          ].map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}
        </div>
        {job.budget_usd && <p className="mt-2 text-xs text-secondary">
          费用预算 ${job.budget_usd.toFixed(2)} · {metrics.pricing_status === "token_only"
            ? "当前模型未配置价格，仅统计 token"
            : metrics.pricing_status === "partial"
            ? `部分调用未配置价格，已估算约 $${((metrics.estimated_cost_usd ?? 0)).toFixed(4)}`
            : `已用约 $${((metrics.estimated_cost_usd ?? 0)).toFixed(4)}`}
        </p>}
      </section>}
      {job.checkpoint && job.checkpoint.status !== "running" && job.checkpoint.status !== "ready" && <p className="mt-2 text-xs text-secondary">
        {job.checkpoint.status === "retrying" ? "正在根据复核意见修订" : job.checkpoint.status === "failed" ? "失败节点已记录，可从已完成课时继续" : ""}
        {job.checkpoint.lesson_index && job.checkpoint.total_lessons
          ? ` · 第 ${job.checkpoint.lesson_index}/${job.checkpoint.total_lessons} 节`
          : ""}
      </p>}
      {metrics && <details className="my-3 rounded-xl border px-3 py-2">
        <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">生成统计与质量检查</summary>
        <dl className="grid gap-2 text-sm sm:grid-cols-2">
          <div><dt className="text-secondary">输入 / 输出 token</dt><dd>{metrics.prompt_tokens ?? 0} / {metrics.completion_tokens ?? 0}</dd></div>
          <div><dt className="text-secondary">已核验对象 / 修订</dt><dd>{metrics.approved ?? 0} / {metrics.revisions ?? 0}</dd></div>
          <div><dt className="text-secondary">结构 / 事实检查失败</dt><dd>{metrics.schema_failures ?? 0} / {metrics.fact_failures ?? 0}</dd></div>
          <div><dt className="text-secondary">资料来源 / 正文证据</dt><dd>{metrics.research_sources ?? 0} / {metrics.research_evidence ?? 0}</dd></div>
        </dl>
        {metrics.planning_strategy === "direct" && <p className="mt-2 text-sm">根据学习目标直接规划短课。</p>}
        {metrics.planning_strategy === "staged" && <p className="mt-2 text-sm">
          {metrics.milestones ? `按 ${metrics.milestones} 个阶段规划课程。` : "按阶段安排课时与验收。"}
        </p>}
        {metrics.planning_strategy === "reverse" && <p className="mt-2 text-sm" data-testid="reverse-strategy">
          课程反推引擎：从结课目标与可观察证据出发，反推能力、里程碑与课时路线。
          {typeof metrics.engine_score === "number" && ` 引擎校验评分 ${(metrics.engine_score * 100).toFixed(0)} 分`}
          {typeof metrics.engine_findings === "number" && `，未通过项 ${metrics.engine_findings} 个`}
          {!!metrics.milestones && `，共 ${metrics.milestones} 个阶段`}。
        </p>}
        {!!metrics.proposals && <p className="mt-2 text-sm">并行分析提出 {metrics.proposals} 项能力候选。</p>}
        {!!metrics.output_budget_bumps && <p className="mt-2 text-xs text-secondary">
          因模型输出被截断，已自动放宽输出预算 {metrics.output_budget_bumps} 次。
        </p>}
        {metrics.last_failure && <p className="mt-2 text-xs text-secondary" data-testid="last-failure">
          {metrics.last_failure.kind === "truncated" ? "输出被截断"
            : metrics.last_failure.kind === "empty" ? "模型空回复"
            : metrics.last_failure.kind === "schema" ? "结构校验未通过" : "事实校验未通过"}
          （第 {metrics.last_failure.attempt} 次{metrics.last_failure.model ? ` · ${metrics.last_failure.model}` : ""}）：
          {metrics.last_failure.detail}
        </p>}
        {[
          {label: "规划质量", report: metrics.plan_quality},
          {label: "最近发布课时质量", report: metrics.lesson_quality},
        ].map(({label, report}) => report && <div key={label} className="mt-3">
          <h4 className="text-sm font-medium">{label}</h4>
          <ul className="mt-1 space-y-1 text-xs">
            {report.checks.map(check => <li key={check.id} className="flex justify-between gap-2">
              <span>{check.title}</span>
              <span>{check.status === "passed" ? "通过" : check.status === "failed" ? "未通过" : "尚未验证"}</span>
            </li>)}
          </ul>
        </div>)}
        {!!metrics.findings?.length && <ul className="mt-2 space-y-2 text-xs">
          {metrics.findings.map((finding, index) => <li key={index}>{finding.perspective} · {finding.target} · {finding.issue}<p>{finding.fix}</p></li>)}
        </ul>}
      </details>}
      <div className="course-task-details">
      {course && <details open className="rounded-xl border px-3 py-1">
        <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">课程设计 · {course.lessons.length} 节</summary>
        <ol className="max-h-[26rem] list-decimal space-y-2 overflow-y-auto pb-2 pl-6 text-sm">
          {(course.outline ?? []).map((node, index) =>
            <li key={node.id} className="break-words pl-1">
              <span className="font-medium">{node.title}</span> <span className="text-xs text-secondary">{node.kind}</span>
              {node.checkpoint && <span className="ml-2 rounded-md bg-brand/10 px-2 py-1 text-xs text-[var(--link)]">
                {index === course.lessons.length - 1 ? "结课挑战" : "阶段验收"}</span>}
              {node.objective && <p className="mt-0.5 opacity-75">{node.objective}</p>}
              {node.practice && <details className="mt-1 text-xs leading-5">
                <summary className="cursor-pointer text-[var(--link)]">任务与验收</summary>
                <p>{node.problem}</p><p>{node.practice}</p>
                {node.checkpoint && <p className="whitespace-pre-line">独立验收 · {node.checkpoint.variant}{"\n"}{node.checkpoint.evidence}</p>}
                {!!node.prerequisites?.length && <p>前置课 · {node.prerequisites.map(id => lessonTitles.get(id) ?? id).join("、")}</p>}
              </details>}
            </li>)}
        </ol>
      </details>}
      {(contract || course?.domain || metrics?.domain || course?.project) && <div className="course-task-inspector">
        {contract && <ContractDetails contract={contract}/>}
        {(course?.domain ?? metrics?.domain) && <DomainDetails domain={(course?.domain ?? metrics?.domain)!}/>}
        {course?.project && course.capabilities && course.milestones && <CourseDesignDetails
          project={course.project} capabilities={course.capabilities} milestones={course.milestones}/>}
      </div>}
      </div>
    </section>;
}

function CourseAssistant({selectedModel, modelField, modelNotice, hydrated}: {
  selectedModel?: ActiveProvider | null; modelField: ReactNode; modelNotice: ReactNode; hydrated: boolean;
}) {
  const {busy, start, draft, setDraft, persistentJobs, ask, asking} = useStudio();
  const {goal, webSearch, allLessons, budgetUsd, turns, brief, answer} = draft;
  const router = useRouter();
  const input = useRef<HTMLTextAreaElement>(null);
  const ready = !!brief && !brief.question;
  const text = brief ? answer : goal;
  useEffect(() => {
    if (brief && !asking) {
      input.current?.focus({preventScroll: true});
      input.current?.scrollIntoView({block: "nearest"});
    }
  }, [brief, asking]);
  function generate() {
    if (!selectedModel || busy || asking) return;
    void start(selectedModel);
    router.push(COURSE_TASK_URL);
  }

  return <form className="course-assistant" inert={!hydrated}
      onSubmit={event => {
        event.preventDefault();
        if (!selectedModel || asking || busy || !text.trim()) return;
        if (persistentJobs) void ask(selectedModel);
        else generate();
      }}>
      <div className="course-goal-group course-panel">
        <div className="studio-section-label"><MessageCircle size={16}/>课程设计对话</div>
        {modelNotice}
        {busy && <div role="status" className="course-notice bg-[var(--accent-soft)]">
          <span>已有任务正在生成，完成后可提交新目标。</span>
          <Link className="font-medium text-[var(--link)] hover:underline" href={COURSE_TASK_URL}>查看进度 →</Link>
        </div>}
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-xl font-semibold">{brief || asking ? "梳理课程需求" : "想学会做什么？"}</h2>
          {brief && <button type="button" disabled={asking || busy} className="text-xs text-secondary hover:underline"
            onClick={() => setDraft(current => ({...current, brief: undefined, turns: [], answer: "", interviewError: undefined}))}>重新梳理目标</button>}
        </div>
        <div role="log" aria-label="开课对话" className="course-dialog flex flex-col gap-3 break-words text-sm leading-6">
          {!brief && !asking && <p className="text-secondary">描述想完成的作品或想解决的问题，AI 会根据你的目标和经验自动判断学习基础。</p>}
          {(brief || asking) && <p className="course-message">{goal}</p>}
          {turns.map((turn, index) => <div className="grid gap-2" key={index}>
            {turn.question && <p>{turn.question}</p>}<p className="course-message">{turn.answer}</p>
          </div>)}
          {asking && brief?.question && <p className="font-medium">{brief.question}</p>}
          {asking && answer && <p className="course-message">{answer}</p>}
          {asking && <p role="status" className="flex items-center gap-2 text-secondary"><Loader2 size={15} className="animate-spin"/>正在梳理需求…</p>}
          {brief && !asking && <div className="course-confirmation">
            <p className="font-medium">{ready ? "请确认课程需求" : "已了解的需求"} · {brief.level}</p>
            <p className="mt-1">{brief.summary}</p>
            {ready && <Action className="mt-3" disabled={busy || !selectedModel || !!answer.trim()} onClick={generate}>
              <WandSparkles size={16}/>{allLessons ? "生成全部课时" : "生成我的课程"}
            </Action>}
          </div>}
          {!asking && brief?.question && <p className="font-medium">{brief.question}</p>}
        </div>
        <LearningError text={draft.interviewError ?? ""}/>
        {brief?.question && !asking && <div className="flex flex-wrap gap-2" aria-label="建议回答">
          {brief.choices.map(choice => <button key={choice} type="button" disabled={busy || !selectedModel}
            onClick={() => selectedModel && void ask(selectedModel, choice)}
            className="rounded-xl border px-3 py-2 text-left text-sm hover:border-brand hover:bg-brand/5">{choice}</button>)}
          <button type="button" onClick={() => input.current?.focus()} className="px-2 text-sm text-[var(--link)]">自定义回答</button>
        </div>}
        <div className="course-input">
          <textarea ref={input} aria-label={brief ? "自定义回答" : "学习目标"} disabled={asking}
            className="block w-full resize-y bg-transparent p-2 text-sm leading-6"
            rows={brief ? 2 : 3} maxLength={600} placeholder={ready ? "还想调整什么？在这里补充" : brief ? "输入自己的回答…" : "例如，我会一点 Python，想学会自动整理每周的销售报表。"}
            value={text} onKeyDown={event => {
              if (event.key === "Enter" && !event.shiftKey && !event.nativeEvent.isComposing) {
                event.preventDefault();
                event.currentTarget.form?.requestSubmit();
              }
            }} onChange={event => {
              const value = event.target.value;
              setDraft(current => ({...current, [brief ? "answer" : "goal"]: value, interviewError: undefined}));
            }}/>
          <div className="flex flex-wrap items-center justify-between gap-2 pl-2">
            <span className="text-xs text-secondary">Shift + Enter 换行</span>
            <Action type="submit" busy={asking} className="min-h-9 px-3 py-1.5" disabled={busy || !text.trim() || !selectedModel}>
              {persistentJobs ? ready ? "补充需求" : brief ? "发送回答" : "发送目标" : "生成我的课程"}<ArrowUp size={15}/>
            </Action>
          </div>
        </div>
        {!brief && !asking && <div className="course-examples" role="group" aria-label="学习目标示例">
          {topics.map(({name, goal: example, icon: Icon}) => <button type="button" key={name} aria-pressed={goal === example}
            onClick={() => {setDraft(current => ({...current, goal: example, interviewError: undefined})); input.current?.focus();}}>
            <Icon size={15} aria-hidden="true"/>{name}
          </button>)}
        </div>}
      </div>
      <aside className="studio-inspector" aria-label="课程配置">
      <fieldset disabled={asking || busy} className="course-create-options course-panel" aria-label="课程生成选项">
        <div className="studio-section-label"><SlidersHorizontal size={16}/>生成设置</div>
        <div className="course-fields">
          {modelField}
          {persistentJobs &&
          <label className="block text-sm font-medium">
            生成范围
            <select value={allLessons ? "all" : "first"} onChange={event => {
              const allLessons = event.target.value === "all";
              setDraft(current => ({...current, allLessons}));
            }}>
              <option value="first">大纲和第一课</option>
              <option value="all">大纲和全部课时</option>
            </select>
          </label>}
          {persistentJobs && <label className="block text-sm font-medium">
            费用预算（美元）
            <input type="number" min="0.01" max="1000" step="0.01" value={budgetUsd ?? ""}
              placeholder="不设上限"
              inputMode="decimal" aria-describedby="course-budget-description"
              onChange={event => {
                const value = event.target.value;
                const parsed = value ? Number(value) : undefined;
                setDraft(current => ({...current, budgetUsd: parsed && Number.isFinite(parsed) && parsed > 0 && parsed <= 1000 ? parsed : undefined}));
              }}/>
          </label>}
        </div>
        <p id="course-budget-description" className="mt-2 text-xs leading-5 text-secondary">
          课时与内容按目标规划。{allLessons ? "全部生成耗时较长，后续课件无法根据作答调整。" : "后续课时按需生成，可根据近期作答调整难度。"}
          {budgetUsd ? ` 达到约 $${budgetUsd.toFixed(2)} 的可计价费用后会暂停，已完成课件会保留。未配置价格的模型仍以 token 统计。` : " 可设置费用上限，便于控制长课程成本。"}
        </p>
        <label className="studio-switch">
          <Globe size={18} aria-hidden="true"/>
          <span className="min-w-0 flex-1">
            <span className="font-medium">联网查资料</span>
            <span id="course-search-description" className="mt-0.5 block text-xs leading-5 text-secondary">
              搜索与学习目标相关的资料。
            </span>
          </span>
          <input type="checkbox" checked={webSearch} onChange={event => {
            const webSearch = event.target.checked;
            setDraft(current => ({...current, webSearch}));
          }}
            className="studio-toggle" aria-label="联网查资料" aria-describedby="course-search-description"/>
        </label>
      </fieldset>
      </aside>
    </form>;
}
