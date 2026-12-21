"use client";

import { COURSE_CREATE_URL, courseURL } from "@/lib/courseRoutes";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { friendlyError } from "@/lib/learning";
import { useWorkspace } from "@/lib/workspace";
import { useRuntime } from "./Runtime";
import { Action, ActionLink, CourseCover } from "./LearningUI";
import { Archive, ArrowUpRight, BookOpen, LayoutGrid, List, Search, Trash2 } from "lucide-react";
import type { SubjectSummary } from "@/lib/types";

export function CourseLibrary({courses}: {courses: SubjectSummary[]}) {
  const {desktop} = useRuntime();
  const {refreshSubjects, activeWorkspace} = useWorkspace();
  const [query, setQuery] = useState("");
  const [status, setStatus] = useState<"全部" | SubjectSummary["status"]>("全部");
  const [layout, setLayout] = useState<"list" | "cards">("cards");
  const search = query.trim().toLowerCase();
  const visible = courses.filter(course => (status === "全部" || course.status === status) &&
    `${course.name} ${course.goal ?? ""}`.toLowerCase().includes(search));
  const [archiveOpen, setArchiveOpen] = useState(false);
  const [archived, setArchived] = useState<Awaited<ReturnType<typeof api.listCourseArchive>>["items"]>();
  const [archiveError, setArchiveError] = useState("");
  const [archiveRequest, setArchiveRequest] = useState(0);
  const [confirmation, setConfirmation] = useState<{name: string; id: string; archived?: boolean; archive?: boolean}>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const confirmationDialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const dialog = confirmationDialog.current;
    if (confirmation && !dialog?.open) dialog?.showModal();
    if (!confirmation && dialog?.open) dialog.close();
  }, [confirmation]);

  useEffect(() => {
    if (!desktop || !archiveOpen) return;
    const controller = new AbortController();
    setArchiveError("");
    api.listCourseArchive(controller.signal, activeWorkspace).then(result => {
      if (!controller.signal.aborted) setArchived(result.items);
    }).catch(err => {
      if (!controller.signal.aborted) setArchiveError(friendlyError(err));
    });
    return () => controller.abort();
  }, [archiveOpen, archiveRequest, desktop, activeWorkspace]);

  async function run(action: () => Promise<void>) {
    if (busy) return;
    setBusy(true);
    setError("");
    try {
      await action();
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setBusy(false);
    }
  }

  async function refreshArchive() {
    await refreshSubjects();
    window.dispatchEvent(new Event("lore-course-job"));
    if (archiveOpen) setArchived((await api.listCourseArchive(undefined, activeWorkspace)).items);
  }

  function confirmAction(action: NonNullable<typeof confirmation>) {
    setError("");
    setConfirmation(action);
  }
  return (
    <section aria-label="课程库" className="course-library">
        {!!courses.length && <div className="workspace-metrics mb-5">
          {(["全部", "进行中", "已完成"] as const).map(label => <div key={label}><BookOpen aria-hidden="true"/><span>{label === "全部" ? "全部课程" : label}</span><strong>{label === "全部" ? courses.length : courses.filter(course => course.status === label).length}<small> 门</small></strong></div>)}
        </div>}
        {!courses.length && <div className="library-empty learning-card rounded-2xl border bg-[var(--surface-card)]">
          <BookOpen size={24} aria-hidden="true"/>
          <div>
            <h2 className="font-semibold">还没有课程</h2>
            <p className="mt-1 text-sm text-secondary">写下学习目标，生成课程大纲和第一节课。</p>
          </div>
          <ActionLink href={COURSE_CREATE_URL}>创建第一门课程</ActionLink>
        </div>}
        {error && !confirmation && <p role="alert" className="mb-4 break-words text-sm text-danger">{error}</p>}
        <dialog ref={confirmationDialog} onClose={() => setConfirmation(undefined)} onCancel={event => {if (busy) event.preventDefault();}}
          aria-labelledby="course-confirmation-title"
          className="m-auto w-[min(28rem,calc(100%_-_2rem))] rounded-2xl border bg-[var(--surface-card)] p-5 text-[var(--foreground)] backdrop:bg-[var(--overlay)]">
          {confirmation && <>
          <h2 id="course-confirmation-title" className="break-words font-medium">{confirmation.archive ? "归档" : "永久删除"}「{confirmation.name}」？</h2>
          <p className="mt-1 text-sm">{confirmation.archive
            ? "课程将移到已归档列表，恢复后可以继续学习。"
            : "课件、学习进度、草稿、作答和复习记录将被删除。此操作无法撤销。"}</p>
          {error && <p role="alert" className="mt-2 break-words text-sm text-danger">{error}</p>}
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <Action tone="subtle" disabled={busy} autoFocus onClick={() => setConfirmation(undefined)}>取消</Action>
            <Action tone={confirmation.archive ? "primary" : "danger"} busy={busy} onClick={() => void run(async () => {
              if (confirmation.archive) await api.archiveCourse(confirmation.id, activeWorkspace);
              else if (confirmation.archived) await api.deleteArchivedCourse(confirmation.id, activeWorkspace);
              else await api.deleteCourse(confirmation.id, activeWorkspace);
              setConfirmation(undefined);
              await refreshArchive();
            })}>{confirmation.archive ? "确认归档" : "永久删除"}</Action>
          </div>
          </>}
        </dialog>
        {!!courses.length && <div className="library-tools">
          <div role="group" aria-label="按课程状态筛选">
            {(["全部", "进行中", "已完成", "暂停"] as const).map(option =>
              <button type="button" key={option} aria-pressed={status === option} onClick={() => setStatus(option)}>
                {option}{option === "全部" && <span> {courses.length}</span>}
              </button>)}
          </div>
          <div className="library-view-tools">
            <label><Search size={16} aria-hidden="true"/><input type="search" aria-label="搜索课程" placeholder="搜索课程或学习目标"
              value={query} onChange={event => setQuery(event.target.value)}/></label>
            <div className="library-view-toggle" role="group" aria-label="课程显示方式">
              <button type="button" aria-label="列表" title="列表" aria-pressed={layout === "list"} onClick={() => setLayout("list")}>
                <List size={17} aria-hidden="true"/>
              </button>
              <button type="button" aria-label="卡片" title="卡片" aria-pressed={layout === "cards"} onClick={() => setLayout("cards")}>
                <LayoutGrid size={16} aria-hidden="true"/>
              </button>
            </div>
          </div>
        </div>}
        {!!courses.length && !visible.length && <div className="library-empty" role="status">
          没有符合条件的课程
          <Action className="mt-3" tone="subtle" onClick={() => {setQuery("");setStatus("全部");}}>清除筛选</Action>
        </div>}
        {!!visible.length && <ul className="course-library-grid" data-layout={layout}>
          {visible.map(course => (
            <li key={course.slug} className="library-book flex min-w-0 flex-col">
              <Link href={courseURL(course.slug, activeWorkspace)}
                className="library-course-link group">
                <CourseCover course={course}/>
                <div className="library-course-title">
                  <h2 className="break-words font-semibold">{course.name}</h2>
                  {course.goal && <p className="mt-1 line-clamp-2 break-words text-sm leading-5 text-secondary">{course.goal}</p>}
                </div>
                <span className="library-course-status text-xs" data-status={course.status}>{course.status}</span>
                <div className="library-course-progress">
                  <p className="text-xs text-secondary">已完成 {course.node_done} / {course.node_total} 节</p>
                  {course.node_total > 0 && <progress aria-label={`${course.name}学习进度`} value={course.node_done} max={course.node_total} className="course-progress"/>}
                </div>
                <ArrowUpRight size={17} aria-hidden="true" className="library-course-arrow shrink-0 opacity-55 group-hover:opacity-100"/>
              </Link>
              {desktop && <div className="library-actions">
                <Action tone="subtle" disabled={busy} aria-label={`归档课程 ${course.name}`}
                  onClick={() => confirmAction({name: course.name, id: course.slug, archive: true})}><Archive size={14}/>归档</Action>
                <Action tone="subtle" className="text-danger" disabled={busy} aria-label={`删除课程 ${course.name}`}
                  onClick={() => confirmAction({name: course.name, id: course.slug})}><Trash2 size={14}/>删除</Action>
              </div>}
            </li>
          ))}
        </ul>}
        {desktop && <details className="library-archive"
          onToggle={event => setArchiveOpen(event.currentTarget.open)}>
          <summary className="cursor-pointer font-medium">已归档课程</summary>
          <div className="mt-2 space-y-2">
            {archiveOpen && archiveError && <div role="alert" className="flex flex-wrap items-center gap-3 text-sm">
              {archiveError}<Action tone="subtle" onClick={() => setArchiveRequest(n => n + 1)}>重试</Action>
            </div>}
            {archiveOpen && !archived && !archiveError && <p role="status" className="text-sm opacity-70">正在读取归档课程…</p>}
            {archived?.length === 0 && !archiveError && <p className="text-sm opacity-70">暂无归档课程。</p>}
            {archived?.map(item => <div key={item.id} className="flex flex-wrap items-center gap-3 border-b pb-3 last:border-0 last:pb-0">
              <span className="min-w-0 flex-1 basis-48 break-words text-sm">{item.name}</span>
              <div className="ml-auto flex flex-wrap gap-2">
                <Action tone="subtle" disabled={busy} onClick={() => void run(async () => {
                  await api.restoreCourse(item.id, activeWorkspace);
                  await refreshArchive();
                })}>恢复</Action>
                <Action tone="subtle" className="text-danger" disabled={busy} aria-label={`删除归档课程 ${item.name}`}
                  onClick={() => confirmAction({name: item.name, id: item.id, archived: true})}>删除</Action>
              </div>
            </div>)}
          </div>
        </details>}
    </section>
  );
}
