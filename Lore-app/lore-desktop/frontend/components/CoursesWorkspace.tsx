"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { BookOpen, Sparkles } from "lucide-react";
import { COURSE_CREATE_URL, type LessonSection } from "@/lib/courseRoutes";
import { useWorkspace } from "@/lib/workspace";
import { CourseGraphView } from "./CourseGraphView";
import { CourseLibrary } from "./CourseLibrary";
import { GenerateWizard } from "./GenerateWizard";
import { Action, LearningPage, cn } from "./LearningUI";

export function CoursesWorkspace({initialSection}: {initialSection?: LessonSection} = {}) {
  const params = useSearchParams();
  const {subjects, subjectsLoaded, subjectsError, activeWorkspace, refreshSubjects} = useWorkspace();
  const subject = params.get("subject");
  const creating = !subject && params.get("view") === "create";

  if (subject) return <CourseGraphView subject={subject} initialSection={initialSection} key={JSON.stringify([params.get("workspace") ?? activeWorkspace, subject])}/>;

  return <LearningPage className={creating ? "flex min-h-full w-full max-w-none flex-col" : undefined}>
    <header className="mb-6">
      <h1 className="text-3xl font-semibold tracking-tight">我的课程</h1>
      <nav aria-label="课程区" className="mt-4 flex w-fit max-w-full gap-1 rounded-xl border bg-[var(--surface-subtle)] p-1">
        {[
          {href: "/courses", label: "课程库", icon: BookOpen, active: !creating},
          {href: COURSE_CREATE_URL, label: "AI 开课", icon: Sparkles, active: creating},
        ].map(({href, label, icon: Icon, active}) =>
          <Link key={href} href={href} aria-current={active ? "page" : undefined}
            className={cn("flex min-h-9 items-center gap-2 rounded-lg px-3 text-sm transition-colors",
              active ? "bg-[var(--surface-card)] font-semibold text-[var(--link)] shadow-xs" : "hover:bg-[var(--muted)]")}>
            <Icon size={16} aria-hidden="true"/>{label}
          </Link>)}
      </nav>
    </header>
    {creating ? <GenerateWizard/> : <>
      {subjectsError && <div role="alert" className="mb-4 flex flex-wrap items-center gap-3 rounded-xl border p-3 text-sm">
        暂时无法读取课程库。<Action tone="subtle" onClick={() => void refreshSubjects()}>重新加载</Action>
      </div>}
      {subjectsLoaded ? <CourseLibrary courses={subjects}/> : !subjectsError && <p role="status" className="text-sm opacity-75">正在读取课程库…</p>}
    </>}
  </LearningPage>;
}
