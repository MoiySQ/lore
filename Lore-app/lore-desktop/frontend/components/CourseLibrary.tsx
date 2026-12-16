"use client";

import { COURSE_CREATE_URL, courseURL } from "@/lib/courseRoutes";

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import { friendlyError } from "@/lib/learning";
import { useWorkspace } from "@/lib/workspace";
import { useRuntime } from "./Runtime";
import { Action, ActionLink } from "./LearningUI";
import { ArrowUpRight, BookOpen } from "lucide-react";
import type { SubjectSummary } from "@/lib/types";

export function CourseLibrary({courses}: {courses: SubjectSummary[]}) {
  const {desktop} = useRuntime();
  const {refreshSubjects} = useWorkspace();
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
    api.listCourseArchive(controller.signal).then(result => {
      if (!controller.signal.aborted) setArchived(result.items);
    }).catch(err => {
      if (!controller.signal.aborted) setArchiveError(friendlyError(err));
    });
    return () => controller.abort();
  }, [archiveOpen, archiveRequest, desktop]);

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
    window.dispatchEvent(new Event("studymate-course-job"));
    if (archiveOpen) setArchived((await api.listCourseArchive()).items);
  }

  function confirmAction(action: NonNullable<typeof confirmation>) {
    setError("");
    setConfirmation(action);
  }
  return (
    <section aria-label="课程库">
        {!courses.length && <div className="learning-card rounded-2xl border bg-[var(--surface-card)]">
          <BookOpen size={24} aria-hidden="true" className="mb-3 text-[var(--link)]"/>
          <h2 className="text-lg font-semibold">还没有课程</h2>
          <p className="mb-4 mt-2 text-sm opacity-75">创建的课程会显示在这里。</p>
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
              if (confirmation.archive) await api.archiveCourse(confirmation.id);
              else if (confirmation.archived) await api.deleteArchivedCourse(confirmation.id);
              else await api.deleteCourse(confirmation.id);
              setConfirmation(undefined);
              await refreshArchive();
            })}>{confirmation.archive ? "确认归档" : "永久删除"}</Action>
          </div>
          </>}
        </dialog>
        {!!courses.length && <ul className="course-library-grid grid gap-4">
          {courses.map(course => (
            <li key={course.slug} className="flex min-w-0 flex-col">
              <Link href={courseURL(course.slug)}
                className="learning-card group flex flex-1 flex-col gap-4 rounded-2xl border border-[var(--border)] bg-[var(--surface-card)] transition hover:border-brand/50">
                <div className="flex items-center gap-3">
                  <span className="grid h-10 w-10 shrink-0 place-items-center rounded-xl bg-brand/10 text-[var(--link)]"><BookOpen size={19}/></span>
                  <h2 className="min-w-0 flex-1 break-words text-base font-semibold">{course.name}</h2>
                  <ArrowUpRight size={17} className="shrink-0 opacity-45 group-hover:opacity-100"/>
                </div>
                {course.goal && <p className="line-clamp-2 flex-1 break-words text-sm leading-6 opacity-70">{course.goal}</p>}
                <div className="mt-auto">
                  <p className="mb-2 text-xs opacity-70">已完成 {course.node_done} / {course.node_total} 节</p>
                  {course.node_total > 0 && <progress aria-label={`${course.name}学习进度`} value={course.node_done} max={course.node_total} className="course-progress"/>}
                </div>
              </Link>
              {desktop && <div className="mt-2 flex justify-end gap-2">
                <Action tone="subtle" disabled={busy} aria-label={`归档课程 ${course.name}`}
                  onClick={() => confirmAction({name: course.name, id: course.slug, archive: true})}>归档</Action>
                <Action tone="subtle" className="text-danger" disabled={busy} aria-label={`删除课程 ${course.name}`}
                  onClick={() => confirmAction({name: course.name, id: course.slug})}>删除</Action>
              </div>}
            </li>
          ))}
        </ul>}
        {desktop && <details className="mt-6 rounded-xl border border-[var(--border)] p-4"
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
                  await api.restoreCourse(item.id);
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
