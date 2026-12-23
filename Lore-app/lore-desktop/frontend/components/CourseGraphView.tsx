"use client";

import {useCallback, useEffect, useState} from "react";
import {useRouter, useSearchParams} from "next/navigation";
import Link from "next/link";
import {ArrowLeft, Download, ExternalLink, Loader2, PanelLeftClose, PanelLeftOpen} from "lucide-react";
import {api, ApiError} from "@/lib/api";
import {courseURL, lessonURL, type CourseView, type LessonSection} from "@/lib/courseRoutes";
import {openCourseSource} from "@/lib/learning";
import type {CourseEnvironment} from "@/lib/learning";
import {useWorkspace} from "@/lib/workspace";
import {NodeDetail} from "./NodeDetail";
import {LessonAction} from "./LessonMaterials";
import {SubjectGraphPanel} from "./SubjectGraphPanel";
import {LessonTabs} from "./CourseNavigation";
import {CourseOutline, StudyShell} from "./StudyShell";
import {CourseQualityReport} from "./CourseQualityReport";
import {ContractDetails, ContractEditor, CourseDesignDetails, DomainDetails} from "./CourseDesignDetails";
import {Action, ActionLink, cn, LearningError} from "./LearningUI";
import {useStudio} from "./CourseStudio";
import type {CourseDetail, ExportResult, GraphNode} from "@/lib/types";

const views: {id: CourseView; title: string}[] = [
  {id: "outline", title: "课程大纲"}, {id: "graph", title: "路线图谱"}, {id: "resources", title: "课程环境"},
];

export function CourseGraphView({subject: slug, initialSection}: {subject: string; initialSection?: LessonSection}) {
  const job = useStudio()?.job;
  const deliveredJob = job?.ready && job.course?.target.slug === slug ? job.id : undefined;
  const params = useSearchParams();
  const router = useRouter();
  const {subjects, refreshSubjects, activeWorkspace} = useWorkspace();
  const workspace = params.get("workspace") ?? activeWorkspace;
  const requested = params.get("view");
  const view: CourseView = requested === "graph" || requested === "resources" ? requested : "outline";
  const nodeId = params.get("node");
  const question = params.get("question");
  const practiceVersion = params.get("practiceVersion");
  const requestedSection = params.get("section");
  const section = requestedSection === "reading" || requestedSection === "practice"
    ? requestedSection : initialSection ?? "overview";

  const [course, setCourse] = useState<CourseDetail>();
  const [outlineCollapsed, setOutlineCollapsed] = useState(false);
  const toggleOutline = () => setOutlineCollapsed(value => !value);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [revision, refresh] = useState(0);
  const [actionError, setActionError] = useState("");
  const [exporting, setExporting] = useState(false);
  const [exportResult, setExportResult] = useState<ExportResult>();
  const summary = subjects.find(item => item.slug === slug);
  const summaryVersion = summary ? JSON.stringify(summary) : "";
  useEffect(() => {
    let current = true;
    api.getCourse(slug, workspace).then(data => {
      if (current) {setCourse(data); setLoadError("");}
    }).catch(err => {
      if (current) {
        setCourse(undefined);
        setLoadError(err instanceof ApiError && err.status === 404
          ? "当前工作区找不到这门课程，请回到课程库检查已归档课程或确认工作区。"
          : err instanceof Error ? err.message : "暂时无法读取课程。");
      }
    }).finally(() => {
      if (current) setLoading(false);
    });
    return () => {current = false;};
  }, [slug, workspace, revision, summaryVersion, deliveredJob]);
  useEffect(() => {
    const reload = () => refresh(value => value + 1);
    window.addEventListener("lore-sync-applied", reload);
    return () => window.removeEventListener("lore-sync-applied", reload);
  }, []);

  const select = useCallback((id: string) => {
    if (id !== nodeId) router.push(courseURL(slug, workspace, id, view, section), {scroll: false});
  }, [router, slug, workspace, nodeId, view, section]);
  const recordProgress = useCallback((node: GraphNode) => {
    setCourse(current => current && ({
      ...current,
      graph: {...current.graph, nodes: current.graph.nodes.map(item => item.id === node.id ? {...item, ...node} : item)},
    }));
  }, []);
  async function exportCourse() {
    setExporting(true);
    setExportResult(undefined);
    setActionError("");
    try {
      setExportResult(await api.exportCourse(slug, workspace));
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "暂时无法导出课程。");
    } finally {
      setExporting(false);
    }
  }
  const nodes = course?.graph.nodes ?? [];
  const selected = nodes.find(node => node.id === nodeId);
  const next = nodes.find(node => node.id === course?.recommendation?.target?.id);
  const completed = nodes.filter(node => node.status === "已学完").length;
  const courseGoal = course?.subject.goal;
  const learningView = view === "graph" ? "graph" : "outline";
  if (!course && loadError) return <section className="m-5 rounded-2xl border bg-[var(--surface-card)] p-5">
    <h1 className="mb-2 text-lg font-semibold">无法打开课程</h1>
    <LearningError text={loadError}/>
    <div className="mt-4 flex flex-wrap gap-2">
      <ActionLink href="/courses">返回课程库</ActionLink>
      <Action tone="subtle" busy={loading} onClick={() => {setLoading(true); refresh(value => value + 1);}}>重新读取</Action>
    </div>
  </section>;
  if (selected && selected.published !== false && view !== "resources" && section !== "overview") {
    return <StudyShell key={`${selected.id}:${section}`} target={{slug, workspace, id: selected.id, title: selected.title, courseView: learningView}}
      outlineCollapsed={outlineCollapsed} onToggleOutline={toggleOutline}
      nodes={nodes.filter(node => node.published !== false)} total={nodes.length} section={section} anchor={params.get("anchor") ?? undefined}
      resume={question && practiceVersion ? {question, version: practiceVersion} : undefined} onProgress={recordProgress}/>;
  }

  return <div className="flex h-full min-w-0 flex-col bg-[var(--surface-canvas)]">
    <header className="route-header course-route-header shrink-0 border-b bg-[var(--surface-card)]">
      <div className="course-route-heading">
        <Link href="/courses" className="inline-flex min-h-8 items-center gap-1 text-sm text-[var(--link)] hover:underline">
          <ArrowLeft size={16} aria-hidden="true"/>课程库
        </Link>
        <h1 className="min-w-0 flex-1 text-lg font-semibold" title={course?.subject.name}>{course?.subject.name || "课程路线"}</h1>
        {course && <div className="course-route-actions">
          <Action tone="subtle" busy={exporting} onClick={() => void exportCourse()}><Download size={15}/>导出课程</Action>
        </div>}
      </div>
      <div className="course-route-controls">
        <nav aria-label="课程导航" className="flex flex-wrap gap-1">
          {views.map(item => <Link key={item.id} href={courseURL(slug, workspace, selected?.id, item.id)}
            aria-current={view === item.id ? "page" : undefined} scroll={false}
            className={cn("inline-flex min-h-9 items-center rounded-lg px-3 text-sm",
              view === item.id ? "bg-brand/10 font-semibold text-[var(--link)]" : "hover:bg-[var(--muted)]")}>
            {item.title}
          </Link>)}
        </nav>
        {course && view === "outline" && <button type="button" className="inline-flex min-h-9 items-center gap-2 px-2 text-sm text-[var(--link)]"
          aria-controls="course-outline-sidebar" aria-expanded={!outlineCollapsed} onClick={toggleOutline}>
          {outlineCollapsed ? <PanelLeftOpen size={16} aria-hidden="true"/> : <PanelLeftClose size={16} aria-hidden="true"/>}
          {outlineCollapsed ? "展开大纲" : "收起大纲"}
        </button>}
      </div>
      {course && nodeId && !selected && <p role="status" className="mt-2 text-sm">原课时已移除，当前显示课程总览。</p>}
      <LearningError text={actionError}/>
      {exportResult && <p role="status" className="mt-2 break-all text-sm">已导出 {exportResult.pages} 个页面 · {exportResult.export_dir}</p>}
    </header>
    {loading && <p role="status" className="flex items-center gap-2 p-6 text-sm"><Loader2 size={16} className="animate-spin"/>正在读取课程…</p>}
    {course && (view === "resources" ? <CourseResources
      key={(course.environments ?? []).map(item => `${item.id}:${item.status}:${item.health ?? ""}:${item.entry_url ?? ""}`).join("|")}
      course={course} workspace={workspace}/> :
      <div data-view={view} data-selected={!!selected} data-outline-collapsed={view === "outline" && outlineCollapsed}
        className="course-learning-layout grid min-h-0 flex-1">
        <section id={view === "outline" ? "course-outline-sidebar" : undefined} hidden={view === "outline" && outlineCollapsed}
          className="course-learning-route min-h-0 min-w-0 overflow-y-auto border-[var(--border)] bg-[var(--surface-card)]" aria-label={view === "graph" ? "路线图谱" : "课程大纲"}>
          {view === "graph" ? <SubjectGraphPanel slug={slug} workspace={workspace} detail={course}
            selectedNodeId={nodeId} onSelectNode={select} fixedView="graph"/> :
            <>
              <div className="course-outline-heading">
                <h2>课时目录</h2>
                {selected && <Link className="text-sm font-medium text-[var(--link)] hover:underline"
                  href={courseURL(slug, workspace)} scroll={false}>课程总览</Link>}
              </div>
              <CourseOutline nodes={nodes} target={{slug, workspace, id: selected?.id ?? "", title: ""}}/>
            </>}
        </section>
        {selected ? <section aria-label={selected.title} data-testid="course-node-detail" className="flex min-h-0 min-w-0 flex-col overflow-hidden">
          <header className="flex shrink-0 flex-wrap items-center gap-x-3 border-b bg-[var(--surface-card)] px-4 py-2 sm:px-6">
            <h2 className="min-w-0 flex-auto break-words text-base font-semibold">{selected.title}</h2>
            <LessonTabs target={{slug, id: selected.id, title: selected.title, workspace, courseView: learningView}}
              view="overview" published={selected.published !== false} showPractice={!!selected.checkpoint_required}/>
          </header>
          <CourseNodeContext node={selected} nodes={nodes}/>
          <div className="min-h-0 flex-1 overflow-hidden">
            <NodeDetail key={selected.id} slug={slug} workspace={workspace} node={selected}
              nodeTitles={Object.fromEntries(nodes.map(node => [node.id, node.title]))} courseView={learningView}
              onProgress={recordProgress}/>
          </div>
        </section> : view === "outline" && <section className="course-overview min-h-0 min-w-0 overflow-y-auto px-5 py-6 sm:px-8">
          <div className="course-overview-content">
            <h2 className="text-2xl font-semibold">{!nodes.length ? "等待课程大纲" : completed === nodes.length ? "课程路线已完成" : "课程总览"}</h2>
            {courseGoal && <p className="text-sm leading-6 opacity-80">{courseGoal}</p>}
            {next && <section className="course-continue rounded-2xl border bg-[var(--surface-card)] p-4">
              <h3 className="mb-2 font-semibold">{next.published === false ? "下一课" : "继续学习"} · {next.title}</h3>
              {next.objective && <p className="mb-3 text-sm opacity-80">{next.objective}</p>}
              {course.recommendation?.practice
                ? <ActionLink href={lessonURL({slug, id: next.id, title: next.title, workspace}, course.recommendation.practice)}>继续上次作答</ActionLink>
                : <LessonAction key={next.id} label="继续学习" target={{slug, id: next.id, title: next.title, workspace}}/>}
            </section>}
            {course.recommendation?.reason && !next && <p className="text-sm opacity-80">{course.recommendation.reason}</p>}
            {course.design && <details className="course-design-group">
              <summary className="cursor-pointer text-sm font-semibold">课程设计与贯通检查
                {!!course.coherence?.warnings.length && <span className="ml-2 text-amber-700 dark:text-amber-300">{course.coherence.warnings.length} 项待修复</span>}
              </summary>
              <ContractDetails contract={course.design.contract}/>
              {course.design.domain && <DomainDetails domain={course.design.domain}/>}
              <CourseDesignDetails {...course.design}/>
                {course.coherence && <details className="my-3 rounded-xl border px-3 py-2" open={course.coherence.warnings.length > 0}>
                  <summary className="min-h-8 cursor-pointer content-center text-sm font-medium">
                    长课程贯通检查 · {course.coherence.passed ? "已通过" : `${course.coherence.warnings.length} 项待修复`}
                  </summary>
                  <div className="space-y-2 text-sm">
                    <p className="text-secondary">
                      按能力首次教授、前置依赖、阶段衔接和结课交付自动检查，贯通评分 {course.coherence.score ?? 0} 分，生成成本为零。
                    </p>
                    {course.coherence.warnings.length
                      ? <ul className="list-disc space-y-1 pl-5 text-red-600">{course.coherence.warnings.map(warning => <li key={warning}>{warning}</li>)}</ul>
                      : <p className="text-green-700">每个课时的前置能力都已在此前课时建立。</p>}
                  </div>
                </details>}
              {course.design.revision && <ContractEditor contract={course.design.contract} save={async contract => {
                const result = await api.updateCourseContract(slug, course.design!.revision!, contract, workspace);
                refresh(value => value + 1);
                await refreshSubjects();
                return result.invalidated.length;
              }}/>}
            </details>}
            {!!nodes.length && <CourseQualityReport slug={slug} workspace={workspace} revision={revision}/>}
          </div>
        </section>}
      </div>)}
  </div>;
}

function CourseNodeContext({node, nodes}: {node: GraphNode; nodes: GraphNode[]}) {
  const titles = Object.fromEntries(nodes.map(item => [item.id, item.title]));
  const prerequisites = node.prerequisites.map(id => titles[id] ?? id);
  return <details className="shrink-0 border-b bg-[var(--surface-muted)] px-4 py-2 text-xs sm:px-6">
    <summary className="cursor-pointer font-medium text-[var(--foreground)]">
      这节课为什么在这里
      <span className="ml-2 text-secondary">
        {prerequisites.length ? `前置 ${prerequisites.length} 项` : "没有必须前置"}
      </span>
    </summary>
    <div className="mt-2 grid gap-2 text-secondary sm:grid-cols-2">
      <div>
        <p className="font-medium text-[var(--foreground)]">学习前需要会</p>
        <p>{prerequisites.length ? prerequisites.join("、") : "可以从当前课程起点开始。"}</p>
      </div>
      <div>
        <p className="font-medium text-[var(--foreground)]">本课新增能力</p>
        <p>{node.objective || node.problem || "完成本课目标并留下可观察成果。"}</p>
      </div>
      {!!node.concepts.length && <div className="sm:col-span-2">
        <p className="font-medium text-[var(--foreground)]">本课名词与概念</p>
        <p>{node.concepts.join("、")}</p>
      </div>}
    </div>
  </details>;
}

function CourseResources({course, workspace}: {course: CourseDetail; workspace?: string | null}) {
  const [items, setItems] = useState(() => course.environments ?? []);
  const [runResults, setRunResults] = useState<Record<string, {status: string; stdout: string; stderr: string; exit_code: number | null}>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const [error, setError] = useState("");
  async function environmentAction(id: string, action: "provision" | "start" | "run" | "health" | "stop" | "cleanup") {
    if (action === "cleanup" && !window.confirm("清理后将删除课程环境文件，之后需要重新创建。确定继续吗？")) return;
    setBusy(`${id}:${action}`);
    setError("");
    try {
      if (action === "cleanup") {
        const result = await api.cleanupCourseEnvironment(course.subject.slug, id, workspace);
        setItems(current => current.map(item => item.id === id ? result : item));
        return;
      }
      if (action === "run") {
        const runResult = await api.runCourseProject(course.subject.slug, id, undefined, workspace);
        setRunResults(current => ({...current, [id]: runResult}));
        const result = await api.healthCourseEnvironment(course.subject.slug, id, workspace);
        setItems(current => current.map(item => item.id === id ? result : item));
        return;
      }
      const result = action === "provision"
        ? await api.provisionCourseEnvironment(course.subject.slug, id, workspace)
        : action === "start"
        ? await api.startCourseEnvironment(course.subject.slug, id, workspace)
        : action === "health"
          ? await api.healthCourseEnvironment(course.subject.slug, id, workspace)
          : await api.stopCourseEnvironment(course.subject.slug, id, workspace);
      setItems(current => current.map(item => item.id === id ? result : item));
    } catch (err) {
      setError(err instanceof Error ? err.message : "环境操作失败。");
    } finally {
      setBusy(null);
    }
  }
  const research = course.research;
  const contract = course.design?.contract;
  const statusLabels: Record<string, string> = {
    planned: "待生成", configured: "已配置", starting: "启动中", ready: "运行中",
    completed: "已完成", offline: "未运行", error: "异常", external: "需自备环境",
  };
  const validationStatusLabels: Record<string, string> = {
    passed: "已验证", partial: "部分验证", failed: "验证失败", blocked: "验证未通过", unverified: "未验证",
  };
  const sourceTypeLabels: Record<string, string> = {
    official: "官方", educational: "教育机构", reference: "参考", community: "社区", unknown: "其他",
  };
  const searchStatusLabels: Record<string, string> = {
    ok: "检索正常", partial: "部分查询失败", failed: "检索失败", disabled: "未开启联网",
  };
  const executionStatusLabels: Record<string, string> = {
    passed: "已执行并通过", partial: "部分执行", failed: "执行失败", skipped: "未执行代码",
  };
  return <section className="course-resources min-h-0 min-w-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8">
    <div className="mx-auto max-w-3xl space-y-5">
      <section className="rounded-2xl border bg-[var(--surface-card)] p-4">
        <div className="flex flex-wrap items-baseline justify-between gap-2">
          <h2 className="text-xl font-semibold">课件验证</h2>
          <span className={course.validation?.status === "passed" ? "text-sm text-green-700" : "text-sm text-secondary"}>
            {validationStatusLabels[course.validation?.status ?? ""] ?? "尚未验证"}
          </span>
        </div>
        <p className="mt-2 text-sm text-secondary">
          课程示例会在生成时通过受控运行时检查，结果和可复核证据保存在本地课程目录。
        </p>
        {course.validation && <div className="mt-3 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div><p className="text-secondary">运行次数</p><p className="mt-1 font-medium">{course.validation.runs}</p></div>
          <div><p className="text-secondary">通过动作</p><p className="mt-1 font-medium">{course.validation.passed_actions}</p></div>
          <div><p className="text-secondary">失败动作</p><p className="mt-1 font-medium">{course.validation.failed_actions}</p></div>
          <div><p className="text-secondary">执行状态</p><p className="mt-1 font-medium">{executionStatusLabels[course.validation.execution_status] ?? course.validation.execution_status}</p></div>
        </div>}
        {course.validation?.status === "unverified" && <p className="mt-3 text-xs text-secondary">
          尚未产生可自动执行的示例验证记录：这表示没有运行过示例代码，不等于已经验证通过。
        </p>}
      </section>
      <header className="flex flex-wrap items-baseline justify-between gap-2">
        <h2 className="text-xl font-semibold">课程环境</h2>
        <span className="text-sm text-secondary">{items.filter(item => item.status === "ready").length} / {items.length} 个环境运行中</span>
      </header>
      {!items.length && <p className="rounded-xl border p-4 text-sm text-secondary">本课程无需独立运行环境。</p>}
      {!!items.length && <div className="space-y-3">
        {items.map((item: CourseEnvironment) => <div key={item.id} className="rounded-2xl border bg-[var(--surface-card)] p-4 text-sm">
          <div className="flex items-center justify-between gap-2">
            <h3 className="font-semibold">{item.name}</h3>
            <span className={item.health === "ready" ? "text-xs text-green-700" : "text-xs text-secondary"}>
              {item.health === "ready" ? "可用" : statusLabels[item.status] ?? item.status}
            </span>
          </div>
          <p className="mt-1 text-secondary">{item.purpose}</p>
          {item.runtime && <p className="mt-2 text-xs text-secondary">运行时 · {item.runtime}</p>}
          {(item.external || item.kind === "external" || item.kind === "generic")
            ? <div className="mt-2 space-y-1 text-xs text-secondary">
                <p>该环境不由 Lore 安装或启动；请按下面的步骤自行准备并验证。</p>
                {item.setup.length > 0 && <div><p className="font-medium text-primary">准备步骤</p>
                  <ol className="mt-1 list-decimal space-y-0.5 pl-4">{item.setup.map((step, i) => <li key={i}>{step}</li>)}</ol></div>}
                {item.verify.length > 0 && <div><p className="font-medium text-primary">自检</p>
                  <ol className="mt-1 list-decimal space-y-0.5 pl-4">{item.verify.map((step, i) => <li key={i}>{step}</li>)}</ol></div>}
                {item.cleanup.length > 0 && <div><p className="font-medium text-primary">完成后清理</p>
                  <ol className="mt-1 list-decimal space-y-0.5 pl-4">{item.cleanup.map((step, i) => <li key={i}>{step}</li>)}</ol></div>}
              </div>
            : <p className="mt-2 text-xs text-secondary">课程环境按需准备</p>}
          {!!item.artifacts?.length && <details className="my-3 rounded-lg border px-3 py-2">
            <summary className="min-h-8 cursor-pointer content-center font-medium">项目产物（{item.artifacts.length}）</summary>
            <ul className="divide-y">
              {item.artifacts.map(artifact => <li key={artifact.id} className="flex flex-wrap items-baseline justify-between gap-2 py-2">
                <span>{artifact.name}</span><code className="max-w-full break-all text-xs text-secondary">{artifact.path}</code>
              </li>)}
            </ul>
          </details>}
          {item.error && <p role="alert" className="mt-2 text-xs text-red-600">{item.error}</p>}
          {runResults[item.id] && <div className="mt-3 rounded-lg border bg-[var(--surface-muted)] p-3 text-xs">
            <p className={runResults[item.id].status === "passed" ? "font-medium text-green-700" : "font-medium text-red-700"}>
              {runResults[item.id].status === "passed" ? "项目运行成功" : "项目运行失败"}
              {runResults[item.id].exit_code !== null ? ` · 退出码 ${runResults[item.id].exit_code}` : ""}
            </p>
            {runResults[item.id].stdout && <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap">{runResults[item.id].stdout}</pre>}
            {runResults[item.id].stderr && <pre className="mt-2 max-h-40 overflow-auto whitespace-pre-wrap text-red-700">{runResults[item.id].stderr}</pre>}
          </div>}
          <div className="mt-3 flex flex-wrap gap-2">
            {item.actions?.provision && <Action tone="subtle" busy={busy === `${item.id}:provision`}
              disabled={!!busy}
              onClick={() => void environmentAction(item.id, "provision")}>创建环境</Action>}
            {item.actions?.start && <Action tone="subtle" busy={busy === `${item.id}:start`}
              disabled={!!busy}
              onClick={() => void environmentAction(item.id, "start")}>启动环境</Action>}
            {item.actions?.run && <Action tone="subtle" busy={busy === `${item.id}:run`}
              disabled={!!busy}
              onClick={() => void environmentAction(item.id, "run")}>运行项目</Action>}
            {item.actions?.health && <Action tone="subtle" busy={busy === `${item.id}:health`}
              disabled={!!busy}
              onClick={() => void environmentAction(item.id, "health")}>健康检查</Action>}
            {item.actions?.stop && <Action tone="subtle" busy={busy === `${item.id}:stop`}
              disabled={!!busy}
              onClick={() => void environmentAction(item.id, "stop")}>停止</Action>}
            {item.actions?.cleanup && <Action tone="subtle" busy={busy === `${item.id}:cleanup`}
              disabled={!!busy}
              aria-label={`清理 ${item.name}`}
              onClick={() => void environmentAction(item.id, "cleanup")}>清理环境</Action>}
          </div>
          {item.can_open && item.entry_url
            ? <a href={item.entry_url} className="mt-3 inline-flex text-[var(--link)] hover:underline"
                onClick={event => {event.preventDefault(); openCourseSource(new URL(item.entry_url!));}}>
                打开课程环境 <ExternalLink size={14} className="ml-1" aria-hidden="true"/>
              </a>
            : !(item.external || item.kind === "external" || item.kind === "generic")
              ? <p className="mt-3 text-xs text-secondary">环境会在需要时准备</p>
              : null}
        </div>)}
      </div>}
      {error && <p role="alert" className="text-sm text-red-600">{error}</p>}
      <h2 className="pt-2 text-lg font-semibold">参考资料</h2>
      {research && <div className="rounded-2xl border bg-[var(--surface-card)] p-4 text-sm" data-testid="research-status">
        <p className="font-medium">{searchStatusLabels[research.search_status ?? ""] ?? "检索状态未知"}
          {research.provider ? ` · ${research.provider}` : ""}
          {research.searched_on ? ` · ${research.searched_on}` : ""}</p>
        <p className="mt-1 text-xs text-secondary">
          可用来源 {research.sources.length} 个 · 正文证据 {research.evidence_chunks?.length ?? 0} 段
          {research.query_results?.length ? ` · 已执行查询 ${research.query_results.length} 条` : ""}
        </p>
        {research.failure_reason && <p className="mt-1 text-xs text-amber-700">未检索到资料的原因：{research.failure_reason}</p>}
        {!!research.query_results?.length && <details className="mt-2 text-xs">
          <summary className="min-h-8 cursor-pointer content-center font-medium">检索查询与结果（{research.query_results.length}）</summary>
          <ul className="mt-1 space-y-1">
            {research.query_results.map((item, index) => <li key={`${item.query}-${index}`} className="break-words">
              <span>{item.query}</span>
              <span className="ml-2 text-secondary">{item.provider} · {item.status === "ok" ? `${item.result_count} 条` : item.status === "empty" ? "无结果" : "失败"}
                {item.error ? `（${item.error}）` : ""}</span>
            </li>)}
          </ul>
        </details>}
      </div>}
      {research?.research_summary && <p className="text-sm text-secondary">{research.research_summary}</p>}
      {contract?.environment && <div className="space-y-2 rounded-2xl border bg-[var(--surface-card)] p-4 text-sm">
        <h3 className="font-semibold">{contract.environment}</h3>
        {contract.constraints.map((constraint, index) => <p key={index}>{constraint}</p>)}
      </div>}
      {research?.sources.length ? <ul className="divide-y rounded-2xl border bg-[var(--surface-card)]">
        {research.sources.map(source => <li key={source.url} className="p-4">
          <a href={source.url} target="_blank" rel="noreferrer" className="flex items-start gap-2 break-words text-sm text-[var(--link)] hover:underline"
            onClick={event => {event.preventDefault(); openCourseSource(new URL(source.url));}}>
            <ExternalLink size={15} className="mt-0.5 shrink-0"/><span className="min-w-0">{source.title}</span>
          </a>
          <p className="mt-1 text-xs text-secondary">
            {sourceTypeLabels[source.source_type ?? "unknown"] ?? "其他"}{source.fetched_on ? ` · 抓取于 ${source.fetched_on}` : ""}
          </p>
          {research.evidence_chunks?.filter(chunk => chunk.url === source.url).map(chunk =>
            <p key={chunk.content_hash} className="mt-2 text-xs leading-5 text-secondary">{chunk.text}</p>)}
        </li>)}
      </ul> : <p className="text-sm opacity-75">{research?.status === "disabled" ? "创建课程时未开启联网查找资料。"
        : research?.status === "unavailable" ? "本次搜索暂无可用参考资料。" : "这门课暂无公开参考资料。"}</p>}
    </div>
  </section>;
}
