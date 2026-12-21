"use client";

import { redirect, useSearchParams } from "next/navigation";
import { Sparkles } from "lucide-react";
import { COURSE_CREATE_URL, type LessonSection } from "@/lib/courseRoutes";
import { useWorkspace } from "@/lib/workspace";
import { CourseGraphView } from "./CourseGraphView";
import { CourseLibrary } from "./CourseLibrary";
import { Action, ActionLink, LearningPage } from "./LearningUI";

export function CoursesWorkspace({initialSection}: {initialSection?: LessonSection} = {}) {
  const params = useSearchParams();
  const {subjects, subjectsLoaded, subjectsError, activeWorkspace, refreshSubjects} = useWorkspace();
  const subject = params.get("subject");

  if (subject) return <CourseGraphView subject={subject} initialSection={initialSection} key={JSON.stringify([params.get("workspace") ?? activeWorkspace, subject])}/>;
  if (params.get("view") === "create") redirect(COURSE_CREATE_URL);

  return <LearningPage className="courses-desk">
    <header className="courses-header mb-6">
      <div><h1 className="desk-title">我的课程</h1><p className="workspace-subtitle">管理学习计划、课件和课程进度。</p></div>
      {!!subjects.length && <ActionLink href={COURSE_CREATE_URL}><Sparkles size={16} aria-hidden="true"/>新建课程</ActionLink>}
    </header>
    {subjectsError && <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border p-3 text-sm">
      暂时无法读取课程库。<Action tone="subtle" onClick={() => void refreshSubjects()}>重新加载</Action>
    </div>}
    {subjectsLoaded ? <CourseLibrary courses={subjects}/> : !subjectsError && <p role="status" className="text-sm opacity-75">正在读取课程库…</p>}
  </LearningPage>;
}
