import { api, normalizeError } from "./api";
import {lessonURL, type LessonTarget} from "./courseRoutes";
import type {ActiveProvider, LessonAvailability} from "./types";

export {lessonURL, practiceURL, type LessonTarget} from "./courseRoutes";

export type LearningContract = {
  subject: string; level: string; known: string[]; environment: string; deliverable: string;
  must_have: string[]; acceptance: string[]; constraints: string[]; assumptions: string[];
  out_of_scope: string[]; minutes_per_lesson: number; lessons?: number | null; route: string;
};
export type VerificationMode = "exact_result" | "tolerance_result" | "choice" | "artifact_evidence" | "rubric" | "hybrid";
export type DomainProfile = {domain_id: string; artifact_mode: string; verification_mode: VerificationMode;
  risk_level: "low" | "medium" | "high"; source_policy: string[]; toolchain: string[]; common_misconceptions: string[]};
export type CourseCapability = {id: string; name: string; requires: string[]; evidence: string; transfer: string; covers: number[];
  kind: "concept" | "procedure" | "representation" | "decision" | "construction" | "verification" | "transfer";
  verification: VerificationMode; interfaces: string[]; formats: string[]};
export type CourseMilestone = {id: string; deliverable: string; evidence: string[]; variant: string; lessons: {title: string; teaches: string[]; goal: string}[]};
export type CourseDesign = {contract: LearningContract; domain?: DomainProfile; project: {files: string[]; interfaces: {id: string; name: string; input: string; output: string; error_policy: string}[]; formats: {id: string; name: string; fields: string[]}[]};
  capabilities: CourseCapability[]; milestones: CourseMilestone[]; final_checks: number[]; revision?: string};
export type CourseOutlineNode = {id: string; title: string; objective: string; kind?: string; problem?: string; practice?: string;
  prerequisites?: string[]; teaches?: string[]; requires?: string[]; checkpoint?: {task: string; variant: string; evidence: string} | null};
export type CourseJobCourse = {name: string; lessons: string[]; target: LessonTarget; purpose?: string; depth?: string; tool?: string;
  contract?: LearningContract; domain?: DomainProfile; project?: CourseDesign["project"]; capabilities?: CourseCapability[]; milestones?: CourseMilestone[];
  final_checks?: number[]; outline?: CourseOutlineNode[]; design?: CourseDesign};
export type CourseTurn = {question: string; answer: string};
export type CourseBrief = {summary: string; level: string; question: string; choices: string[]; contract?: LearningContract | null};
export type CourseJob = {
  depth?: string;
  id: string;
  status: "queued" | "running" | "cancelling" | "cancelled" | "failed" | "ready";
  goal?: string;
  level?: string;
  milestone?: number;
  all_lessons?: boolean;
  completed_lessons?: number;
  model?: ActiveProvider | null;
  kind?: "course" | "lesson";
  ticket?: string | null;
  stage: string;
  error: string;
  ready: boolean;
  started: boolean;
  course: CourseJobCourse | null;
  metrics?: {requests: number; prompt_tokens: number; completion_tokens: number; hits: number; shared: number; revisions: number;
    approved: number; schema_failures: number; fact_failures: number; seconds?: number; used?: Record<string, number>;
    missing?: string; contract?: LearningContract; domain?: DomainProfile; proposals?: number; milestones?: number;
    planning_strategy?: "direct" | "parallel" | "staged";
    research_sources?: number; research_evidence?: number;
    prompt_cache_hit_tokens?: number; prompt_cache_miss_tokens?: number; planning_requests?: number;
    plan_quality?: {checks: {id: string; title: string; status: "passed" | "failed" | "skipped"}[]};
    lesson_quality?: {node_id: string; checks: {id: string; title: string; status: "passed" | "failed" | "skipped"}[]};
    limits?: Record<string, number>; last_role?: string;
    findings?: {target: string; perspective: string; blocking: boolean; issue: string; fix: string}[];
    repairs?: {target: string; perspective: string; blocking: boolean; issue: string; fix: string}[];
    calls?: {role: string; status: string; ms: number; prompt_tokens?: number; completion_tokens?: number}[]};
};

export function openCourseSource(url: URL) {
  const desktop = navigator.userAgent.includes(" LoreDesktop/");
  window.open(url.href, desktop ? "lore-course-source" : "_blank", desktop ? undefined : "noopener,noreferrer");
}

export async function prepareLesson(target: LessonTarget, update: (text: string) => void) {
  const {slug, id, workspace} = target;
  const existing = await api.listLessons(slug, workspace);
  if (existing.lessons.some(item => item.node_id === id && (item.availability?.state === "ready" || !item.availability))) return;
  const jobId = crypto.randomUUID();
  let job = await api.createLessonJob(jobId, slug, id);
  const controller = new AbortController();
  while (job.status === "queued" || job.status === "running" || job.status === "cancelling") {
    update(job.stage || "准备课时");
    await new Promise(resolve => window.setTimeout(resolve, 1000));
    job = await api.getCourseJobById(jobId, controller.signal);
  }
  if (job.status !== "ready" || !job.ready) {
    throw new Error(normalizeError(job.error)?.summary || job.error || "课件生成失败，请重试。");
  }
  update(job.stage || "课时已准备好");
}

export function friendlyError(error: unknown) {
  const text = error instanceof Error ? error.message : "服务暂时不可用，请稍后重试。";
  if (/API Key|尚未配置|未配置模型/i.test(text)) return "请先在设置中连接一个 AI 模型。";
  if (/fetch|network|gateway/i.test(text)) return "连接暂时中断，请检查学习服务与模型连接。";
  return text;
}

export type PracticeDraft = {value: string; revision: number};
export type PracticeReview = {
  id: string;
  slug: string;
  node: string;
  content: string;
  question: string;
  prompt: string;
  mistake: string;
  explanation: string;
  due_on: string | null;
  closed: number;
  stale: boolean;
};

export function practiceReviewURL(review: Pick<PracticeReview, "slug" | "node" | "question" | "content">) {
  return lessonURL({slug: review.slug, id: review.node, title: "", workspace: null},
    {question: review.question, version: review.content});
}

export type PracticeResult = {
  answer: string;
  operation: string;
  reference?: {answer: string; criteria: string};
  feedback: ({correct: boolean; option: number; explanation?: string} |
    {correct: boolean; expected_output: string; explanation?: string} |
    {kind: "prediction"; prediction_guide: string; comparison_guide: string; matched?: boolean} |
    (import("./types").GradeResult & {needs_review?: boolean})) | null;
};
export type PracticeQuestionData = {
  tier?: string;
  hint?: string;
  id: string;
  anchor: string;
  q: string;
  kind: "客观题" | "开放题" | "预测验证" | "交付物" | "运行结果";
  sample_code?: string;
  opts?: string[];
  checkpoint?: boolean;
};

export type PracticeState = {
  version: string;
  lesson: {title: string; objective: string; completed?: boolean; availability?: LessonAvailability};
  checkpoint?: {task: string; evidence: string; lab_task: string} | null;
  history: {kind: "draft" | "submission"; question: string; value: string; feedback?: PracticeResult["feedback"]}[];
  items: PracticeQuestionData[];
  drafts: Record<string, PracticeDraft>;
  results: Record<string, PracticeResult>;
};
export type PracticeWrite = {question: string; version: string; expected_revision: number; value: string};
