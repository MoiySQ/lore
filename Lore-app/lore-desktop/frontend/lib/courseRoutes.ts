import type {PracticeResume} from "./types";

export const COURSE_CREATE_URL = "/generate";
export const COURSE_TASK_URL = `${COURSE_CREATE_URL}?view=task`;
export type CourseView = "outline" | "graph" | "resources";
export type LessonSection = "overview" | "reading" | "practice";
export type LessonTarget = {slug: string; id: string; title: string; workspace: string | null; courseView?: "outline" | "graph"};

function courseQuery(slug: string, workspace?: string | null, node?: string | null) {
  const query = new URLSearchParams({subject: slug});
  if (node) query.set("node", node);
  if (workspace) query.set("workspace", workspace);
  return query;
}

function courseSection(query: URLSearchParams, view: CourseView, section: LessonSection) {
  if (view !== "outline") query.set("view", view);
  if (view !== "resources" && section !== "overview") query.set("section", section);
  return "/courses?" + query;
}

export function courseURL(slug: string, workspace?: string | null, node?: string | null,
  view: CourseView = "outline", section: LessonSection = "overview") {
  return courseSection(courseQuery(slug, workspace, node), view, section);
}

export function lessonURL(target: LessonTarget, practice?: PracticeResume, anchor?: string) {
  return practice ? practiceURL(target, practice, anchor) : readingURL(target, undefined, anchor);
}

export function readingURL(target: LessonTarget, resume?: PracticeResume, anchor?: string) {
  const query = courseQuery(target.slug, target.workspace, target.id);
  if (anchor) query.set("anchor", anchor);
  if (resume) {
    query.set("question", resume.question);
    query.set("practiceVersion", resume.version);
  }
  return courseSection(query, target.courseView ?? "outline", "reading");
}

export function practiceURL(target: LessonTarget, resume?: PracticeResume, anchor?: string) {
  const query = courseQuery(target.slug, target.workspace, target.id);
  if (resume) {
    query.set("question", resume.question);
    query.set("practiceVersion", resume.version);
  }
  if (anchor) query.set("anchor", anchor);
  return courseSection(query, target.courseView ?? "outline", "practice");
}
