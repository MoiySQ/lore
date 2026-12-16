import Link from "next/link";
import {ArrowLeft, BookOpen, ClipboardList, List} from "lucide-react";
import {courseURL, lessonURL, practiceURL, type LessonTarget} from "@/lib/courseRoutes";
import {cn} from "./LearningUI";
import type {ReactNode} from "react";

export function LessonNavigation({target, view, courseTitle, children, showPractice = true}: {
  target: LessonTarget;
  view: "overview" | "reading" | "practice";
  courseTitle?: string;
  children?: ReactNode;
  showPractice?: boolean;
}) {
  const course = courseURL(target.slug, target.workspace);
  return <header className="shrink-0 border-b bg-[var(--surface-card)] px-4 py-3 sm:px-6">
    <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
      <Link className="inline-flex min-h-8 shrink-0 items-center gap-1 text-sm text-[var(--link)] hover:underline"
        href={course}><ArrowLeft size={15} aria-hidden="true"/>{courseTitle || "课程路线"}</Link>
      <h1 className="min-w-0 flex-1 break-words text-base font-semibold">{target.title || "课时"}</h1>
    </div>
    <div className="mt-1 flex flex-wrap items-center justify-between gap-2">
      <LessonTabs target={target} view={view} showPractice={showPractice}/>
      {children}
    </div>
  </header>;
}

export function LessonTabs({target, view, published = true, showPractice = true}: {
  target: LessonTarget; view: "overview" | "reading" | "practice"; published?: boolean;
  showPractice?: boolean;
}) {
  const entries = [
    {key: "overview", label: "课时概览", href: courseURL(target.slug, target.workspace, target.id, target.courseView), icon: List},
    {key: "reading", label: "课件", href: lessonURL(target), icon: BookOpen},
    {key: "practice", label: "答题卡", href: practiceURL(target, undefined, view === "practice" ? undefined : "独立验收"), icon: ClipboardList},
  ] as const;
  return <nav aria-label="课时导航" className="flex flex-wrap gap-1">
        {entries.filter(entry => (published || entry.key === "overview") && (showPractice || entry.key !== "practice")).map(({key, label, href, icon: Icon}) => <Link key={key} href={href} scroll={false}
          aria-current={view === key ? "page" : undefined}
          className={cn("inline-flex min-h-9 items-center gap-1.5 rounded-lg px-2.5 text-sm",
            view === key ? "bg-brand/10 font-semibold text-[var(--link)]" : "hover:bg-[var(--muted)]")}>
          <Icon size={15} aria-hidden="true"/>{label}
        </Link>)}
      </nav>;
}
