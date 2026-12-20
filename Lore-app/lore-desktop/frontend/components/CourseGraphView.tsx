"use client";

import {useCallback, useEffect, useState} from "react";
import {useRouter, useSearchParams} from "next/navigation";
import Link from "next/link";
import {ArrowLeft, Download, ExternalLink, Loader2, PanelLeftClose, PanelLeftOpen} from "lucide-react";
import {api} from "@/lib/api";
import {courseURL, lessonURL, type CourseView, type LessonSection} from "@/lib/courseRoutes";
import {openCourseSource} from "@/lib/learning";
import {useWorkspace} from "@/lib/workspace";
import {NodeDetail} from "./NodeDetail";
import {LessonAction} from "./LessonMaterials";
import {SubjectGraphPanel} from "./SubjectGraphPanel";
import {LessonTabs} from "./CourseNavigation";
import {CourseOutline, StudyShell} from "./StudyShell";
import {CourseJobHistory} from "./CourseJobHistory";
import {ContractDetails, ContractEditor, CourseDesignDetails, DomainDetails} from "./CourseDesignDetails";
import {Action, ActionLink, cn, LearningError} from "./LearningUI";
import {useRuntime} from "./Runtime";
import {useStudio} from "./CourseStudio";
import type {CourseDetail, ExportResult, GraphNode, SubjectStatus} from "@/lib/types";

const views: {id: CourseView; title: string}[] = [
  {id: "outline", title: "课程大纲"}, {id: "graph", title: "路线图谱"}, {id: "resources", title: "实践环境与资料"},
];
const statuses: SubjectStatus[] = ["进行中", "暂停", "已完成"];

export function CourseGraphView({subject: slug, initialSection}: {subject: string; initialSection?: LessonSection}) {
  const {shared} = useRuntime();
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
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [revision, refresh] = useState(0);
  const [saving, setSaving] = useState(false);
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
      if (current) setLoadError(err instanceof Error ? err.message : "暂时无法读取课程。");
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
  async function changeStatus(status: SubjectStatus) {
    setSaving(true);
    setActionError("");
    try {
      await api.patchCourse(slug, {status}, workspace);
      setCourse(current => current && ({...current, subject: {...current.subject, status}}));
      await refreshSubjects();
    } catch (err) {
      setActionError(err instanceof Error ? err.message : "课程状态保存失败。");
    } finally {
      setSaving(false);
    }
  }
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
  if (selected && selected.published !== false && view !== "resources" && section !== "overview") {
    return <StudyShell target={{slug, workspace, id: selected.id, title: selected.title, courseView: learningView}}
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
          <span className="course-route-progress">{completed} / {nodes.length} 课时已完成</span>
          <label className="sr-only" htmlFor="course-status">课程状态</label>
          <select id="course-status" data-testid="subject-status" className="rounded-lg border bg-[var(--surface-card)] px-2 py-1"
            value={course.subject.status} disabled={saving} onChange={event => void changeStatus(event.target.value as SubjectStatus)}>
            {statuses.map(status => <option key={status}>{status}</option>)}
          </select>
          <Action tone="subtle" busy={exporting} onClick={() => void exportCourse()}><Download size={15}/>导出课程</Action>
        </div>}
      </div>
      <div className="course-route-controls">
        <nav aria-label="课程导航" className="flex flex-wrap gap-1">
          {views.map(item => <Link key={item.id} href={courseURL(slug, workspace, null, item.id)}
            aria-current={view === item.id ? "page" : undefined} scroll={false}
            className={cn("inline-flex min-h-9 items-center rounded-lg px-3 text-sm",
              view === item.id ? "bg-brand/10 font-semibold text-[var(--link)]" : "hover:bg-[var(--muted)]")}>
            {item.title}
          </Link>)}
        </nav>
        {course && view === "outline" && <button type="button" className="inline-flex min-h-9 items-center gap-2 px-2 text-sm text-[var(--link)]"
          aria-controls="course-outline-sidebar" aria-expanded={!outlineCollapsed} onClick={() => setOutlineCollapsed(value => !value)}>
          {outlineCollapsed ? <PanelLeftOpen size={16} aria-hidden="true"/> : <PanelLeftClose size={16} aria-hidden="true"/>}
          {outlineCollapsed ? "展开大纲" : "收起大纲"}
        </button>}
        {shared && course && <CourseJobHistory key={slug} slug={slug}/>}
      </div>
      {course && nodeId && !selected && <p role="status" className="mt-2 text-sm">原课时已移除，当前显示课程总览。</p>}
      <LearningError text={actionError}/>
      {exportResult && <p role="status" className="mt-2 break-all text-sm">已导出 {exportResult.pages} 个页面 · {exportResult.export_dir}</p>}
    </header>
    {loading && <p role="status" className="flex items-center gap-2 p-6 text-sm"><Loader2 size={16} className="animate-spin"/>正在读取课程…</p>}
    {loadError && <div className="flex flex-wrap items-center gap-3 px-5 py-3">
      <LearningError text={loadError}/><Action tone="subtle" onClick={() => refresh(value => value + 1)}>重新读取</Action>
    </div>}
    {course && (view === "resources" ? <CourseResources course={course}/> :
      <div data-view={view} data-selected={!!selected} data-outline-collapsed={view === "outline" && outlineCollapsed}
        className="course-learning-layout grid min-h-0 flex-1">
        <section id={view === "outline" ? "course-outline-sidebar" : undefined} hidden={view === "outline" && outlineCollapsed}
          className="course-learning-route min-h-0 min-w-0 overflow-y-auto border-[var(--border)] bg-[var(--surface-card)]" aria-label={view === "graph" ? "路线图谱" : "课程大纲"}>
          {view === "graph" ? <SubjectGraphPanel slug={slug} workspace={workspace} detail={course}
            selectedNodeId={nodeId} onSelectNode={select} fixedView="graph"/> :
            <>
              <div className="course-outline-heading">
                <h2>课时目录</h2><span>{completed} / {nodes.length}</span>
              </div>
              <CourseOutline nodes={nodes} target={{slug, workspace, id: selected?.id ?? "", title: ""}}/>
            </>}
        </section>
        {selected ? <section aria-label={selected.title} data-testid="course-node-detail" className="flex min-h-0 min-w-0 flex-col overflow-hidden">
          <header className="shrink-0 border-b bg-[var(--surface-card)] px-4 py-2 sm:px-6">
            <h2 className="mb-1 break-words text-base font-semibold">{selected.title}</h2>
            <LessonTabs target={{slug, id: selected.id, title: selected.title, workspace, courseView: learningView}}
              view="overview" published={selected.published !== false} showPractice={!!selected.checkpoint_required}/>
          </header>
          <div className="min-h-0 flex-1 overflow-hidden">
            <NodeDetail key={selected.id} slug={slug} workspace={workspace} node={selected}
              nodeTitles={Object.fromEntries(nodes.map(node => [node.id, node.title]))} courseView={learningView}
              onProgress={recordProgress}/>
          </div>
        </section> : view === "outline" && <section className="course-overview min-h-0 min-w-0 overflow-y-auto px-5 py-6 sm:px-8">
          <div className="course-overview-content">
            <h2 className="text-2xl font-semibold">{!nodes.length ? "等待课程大纲" : completed === nodes.length ? "课程路线已完成" : "课程总览"}</h2>
            {nodeId && <p role="status" className="text-sm">该课时已从大纲移除。请选择当前大纲中的课时。</p>}
            {courseGoal && <p className="text-sm leading-6 opacity-80">{courseGoal}</p>}
            {next && <section className="course-continue rounded-2xl border bg-[var(--surface-card)] p-4">
              <h3 className="mb-2 font-semibold">{next.published === false ? "下一课" : "继续学习"} · {next.title}</h3>
              {next.objective && <p className="mb-3 text-sm opacity-80">{next.objective}</p>}
              {course.recommendation?.practice
                ? <ActionLink href={lessonURL({slug, id: next.id, title: next.title, workspace}, course.recommendation.practice)}>继续上次作答</ActionLink>
                : <LessonAction key={next.id} label="继续学习" target={{slug, id: next.id, title: next.title, workspace}}/>}
            </section>}
            {course.recommendation?.reason && !next && <p className="text-sm opacity-80">{course.recommendation.reason}</p>}
            {course.design && <section className="course-design-group">
              <h3 className="text-base font-semibold">课程设计</h3>
              <ContractDetails contract={course.design.contract}/>
              {course.design.domain && <DomainDetails domain={course.design.domain}/>}
              <CourseDesignDetails {...course.design}/>
              {course.design.revision && <ContractEditor contract={course.design.contract} save={async contract => {
                const result = await api.updateCourseContract(slug, course.design!.revision!, contract, workspace);
                refresh(value => value + 1);
                await refreshSubjects();
                return result.invalidated.length;
              }}/>}
            </section>}
          </div>
        </section>}
      </div>)}
  </div>;
}

function CourseResources({course}: {course: CourseDetail}) {
  const research = course.research;
  const contract = course.design?.contract;
  return <section className="course-resources min-h-0 min-w-0 flex-1 overflow-y-auto px-5 py-6 sm:px-8">
    <div className="mx-auto max-w-3xl space-y-5">
      <h2 className="text-xl font-semibold">实践环境与资料</h2>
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
          {research.evidence_chunks?.filter(chunk => chunk.url === source.url).map(chunk =>
            <p key={chunk.content_hash} className="mt-2 text-xs leading-5 text-secondary">{chunk.text}</p>)}
        </li>)}
      </ul> : <p className="text-sm opacity-75">{research?.status === "disabled" ? "创建课程时未开启联网查找资料。"
        : research?.status === "unavailable" ? "本次搜索暂无可用参考资料。" : "这门课暂无公开参考资料。"}</p>}
    </div>
  </section>;
}
