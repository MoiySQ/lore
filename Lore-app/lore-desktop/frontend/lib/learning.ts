import { api, normalizeError } from "./api";
import {lessonURL, type LessonTarget} from "./courseRoutes";
import type {ActiveProvider, LessonAvailability} from "./types";

export {lessonURL, practiceURL, type LessonTarget} from "./courseRoutes";

export type LearningContract = {
  subject: string; level: string; known: string[]; environment: string; deliverable: string;
  must_have: string[]; acceptance: string[]; constraints: string[]; assumptions: string[];
  out_of_scope: string[]; minutes_per_lesson: number; lessons?: number | null; route: string;
};
export type CourseEnvironment = {
  id: string; name: string; kind: string; purpose: string; runtime: string;
  status: "planned" | "configured" | "starting" | "ready" | "offline" | "completed" | "error" | "external";
  entry_url?: string | null; entry_path?: string | null; setup: string[]; verify: string[];
  cleanup: string[]; network: string; resources: Record<string, string>; plugin: string;
  plugin_name?: string; project_plugin?: string; project_plugin_name?: string;
  artifacts?: {id: string; name: string; kind: string; path?: string | null; produced_by: string; status: string}[];
  can_open: boolean; warnings: string[]; course_slug?: string;
  pid?: number | null; health?: "unknown" | "ready" | "unreachable" | "failed" | "stopped" | "external" | "static";
  external?: boolean;
  error?: string | null; last_health_check?: number | null;
  actions?: {provision: boolean; start: boolean; run: boolean; health: boolean; stop: boolean; cleanup: boolean};
};
export type EmbeddedTool = {
  id: string; plugin_id: string; mode: string; title: string;
  ui?: {input_schema?: Record<string, unknown>; output_schema?: Record<string, unknown>; action?: string};
  available?: boolean; disabled_reason?: string | null;
};
export type VerificationMode = "exact_result" | "tolerance_result" | "choice" | "artifact_evidence" | "rubric" | "hybrid";
export type DomainProfile = {domain_id: string; artifact_mode: string; verification_mode: VerificationMode;
  risk_level: "low" | "medium" | "high"; source_policy: string[]; toolchain: string[]; common_misconceptions: string[]};
export type CourseCapability = {id: string; name: string; requires: string[]; evidence: string; transfer: string; covers: number[];
  kind: "concept" | "procedure" | "representation" | "decision" | "construction" | "verification" | "transfer";
  verification: VerificationMode; interfaces: string[]; formats: string[]};
export type CourseMilestone = {id: string; deliverable: string; evidence: string[]; variant: string; lessons: {title: string; teaches: string[]; goal: string}[]};
export type CourseDesign = {contract: LearningContract; domain?: DomainProfile; project: {files: string[]; interfaces: {id: string; name: string; input: string; output: string; error_policy: string}[]; formats: {id: string; name: string; fields: string[]}[]; environments?: CourseEnvironment[]};
  capabilities: CourseCapability[]; milestones: CourseMilestone[]; final_checks: number[]; revision?: string};
export type CourseOutlineNode = {id: string; title: string; objective: string; kind?: string; problem?: string; practice?: string;
  prerequisites?: string[]; teaches?: string[]; requires?: string[]; checkpoint?: {task: string; variant: string; evidence: string} | null};
export type CourseJobCourse = {name: string; lessons: string[]; target: LessonTarget; purpose?: string; depth?: string; tool?: string;
  contract?: LearningContract; domain?: DomainProfile; project?: CourseDesign["project"]; capabilities?: CourseCapability[]; milestones?: CourseMilestone[];
  final_checks?: number[]; outline?: CourseOutlineNode[]; design?: CourseDesign; research?: import("./types").CourseDetail["research"]};
export type CourseTurn = {question: string; answer: string};
export type CourseBrief = {summary: string; level: string; question: string; choices: string[]; contract?: LearningContract | null};
export type CostStage = {requests: number; seconds: number; estimated_cost_usd: number | null};
export type CourseEstimate = {
  ready?: boolean;
  reason?: string;
  lesson_count: number;
  lessons_generated: number;
  all_lessons: boolean;
  web_search: boolean;
  model?: string;
  requests: number;
  prompt_tokens: number;
  completion_tokens: number;
  pricing_status: "estimated" | "token_only";
  currency?: string | null;
  cost_usd_low: number | null;
  cost_usd_high: number | null;
  cost_usd_expected: number | null;
  duration_seconds_low: number;
  duration_seconds_high: number;
  assumptions?: string[];
};
export type CourseJob = {
  depth?: string;
  id: string;
  created_at?: number;
  last_attempt_at?: number;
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
  budget_usd?: number | null;
  checkpoint?: {status?: string; phase?: string; node_id?: string | null; lesson_index?: number | null;
    total_lessons?: number; error?: string; error_code?: string; reason?: string} | null;
  phase?: string;
  attempt?: number;
  fallback_model?: string;
  resume_from?: string;
  ready: boolean;
  started: boolean;
  course: CourseJobCourse | null;
  estimate?: CourseEstimate | null;
  metrics?: {requests: number; prompt_tokens: number; completion_tokens: number; hits: number; shared: number; revisions: number;
    approved: number; schema_failures: number; fact_failures: number; seconds?: number; used?: Record<string, number>;
    missing?: string; contract?: LearningContract; domain?: DomainProfile; proposals?: number; milestones?: number;
    planning_strategy?: "reverse";
    /** 独立课程反推引擎的校验评分（0–1）与未通过项数量。 */
    engine_score?: number | null;
    engine_findings?: number;
    /** 因输出被截断/空回复而放宽输出预算的次数。 */
    output_budget_bumps?: number;
    /** 最近一次失败尝试的类型与提示，用于定位模型空回复或截断。 */
    last_failure?: {role: string; kind: "truncated" | "empty" | "schema" | "fact" | string;
      detail: string; attempt: number; model?: string | null; finish_reason?: string | null};
    research_sources?: number; research_evidence?: number;
    prompt_cache_hit_tokens?: number; prompt_cache_miss_tokens?: number; planning_requests?: number;
    plan_quality?: {checks: {id: string; title: string; status: "passed" | "failed" | "skipped"}[]};
    lesson_quality?: {node_id: string; checks: {id: string; title: string; status: "passed" | "failed" | "skipped"}[]};
    limits?: Record<string, number>; last_role?: string;
    findings?: {target: string; perspective: string; blocking: boolean; issue: string; fix: string}[];
    repairs?: {target: string; perspective: string; blocking: boolean; issue: string; fix: string}[];
    calls?: {role: string; status: string; ms: number; prompt_tokens?: number; completion_tokens?: number}[];
    estimated_cost_usd?: number; pricing_status?: "estimated" | "partial" | "token_only" | "unknown";
    routes?: Record<string, number>;
    cost_by_stage?: {design: CostStage; lessons: CostStage; review: CostStage};
    priced_calls?: number; unpriced_calls?: number};
};

export function openCourseSource(url: URL) {
  const desktop = navigator.userAgent.includes(" LoreDesktop/");
  if (desktop) {
    void fetch(`/api/browser/open?url=${encodeURIComponent(url.href)}&browser=default`)
      .then(response => {
        if (!response.ok) throw new Error("browser handoff failed");
      })
      .catch(() => window.open(url.href, "lore-course-source"));
    return;
  }
  window.open(url.href, "_blank", "noopener,noreferrer");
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
    throw new Error(publicJobError(job.error) || normalizeError(job.error)?.summary || "课件生成失败，请重试。");
  }
  update(job.stage || "课时已准备好");
}

export function friendlyError(error: unknown) {
  const text = error instanceof Error ? error.message : "服务暂时不可用，请稍后重试。";
  if (/API Key|尚未配置|未配置模型/i.test(text)) return "请先在设置中连接一个 AI 模型。";
  if (/fetch|network|gateway/i.test(text)) return "连接暂时中断，请检查学习服务与模型连接。";
  return text;
}

// 课程生成是长流程。运行期诊断（审校/校验/协议细节）只进运行日志文件，
// 界面永远只展示可行动的用户结论；旧后端返回的技术性文案在此兜底收敛。
const TECHNICAL_JOB_ERROR = /反推引擎|outline_review|阻断|审校|未通过|校验|引擎|Traceback|\[internal\]|\[upstream|provider_protocol|schema|JSON|编译失败|编译器|发布清单|复核|保留其他结果|输出达到上限|空回复|reverse_|lesson_quality|plan_quality|role/i;
const TECHNICAL_FRIENDLY = "这次生成没有成功，可以重试，或下载运行日志发给开发者协助排查。";

export function publicJobError(text?: string | null): string {
  const value = (text || "").trim();
  if (!value) return "";
  if (value.length > 180 || TECHNICAL_JOB_ERROR.test(value)) return TECHNICAL_FRIENDLY;
  return value;
}

export async function downloadRuntimeLog(jobId: string): Promise<void> {
  const response = await fetch(`/api/course-jobs/${encodeURIComponent(jobId)}/runtime-log`, {cache: "no-store"});
  if (!response.ok) throw new Error("运行日志暂时无法下载，请稍后重试。");
  const blob = await response.blob();
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = `lore-course-job-${jobId}.log`;
  document.body.appendChild(anchor);
  anchor.click();
  anchor.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 1000);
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
