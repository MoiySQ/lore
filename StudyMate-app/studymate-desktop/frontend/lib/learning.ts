import { api, normalizeError, produceNode } from "./api";
import {lessonURL, type LessonTarget} from "./courseRoutes";
import type {LessonAvailability} from "./types";

export {lessonURL, practiceURL, type LessonTarget} from "./courseRoutes";

export type CourseJobCourse = {name: string; lessons: string[]; target: LessonTarget;
  outline?: {id: string; title: string; objective: string}[]};
export type CourseJob = {
  id: string;
  status: "queued" | "running" | "cancelling" | "cancelled" | "failed" | "ready";
  goal?: string;
  level?: string;
  milestone?: number;
  kind?: "course" | "lesson";
  ticket?: string | null;
  stage: string;
  error: string;
  ready: boolean;
  started: boolean;
  course: CourseJobCourse | null;
};

export function openCourseSource(url: URL) {
  const desktop = navigator.userAgent.includes(" StudyMateDesktop/");
  window.open(url.href, desktop ? "studymate-course-source" : "_blank", desktop ? undefined : "noopener,noreferrer");
}

export async function prepareLesson(target: LessonTarget, update: (text: string) => void) {
  const {slug, id, workspace} = target;
  const existing = await api.listLessons(slug, workspace);
  if (existing.lessons.some(item => item.node_id === id && (item.availability?.state === "ready" || !item.availability))) return;
  let finished = false;
  let error = "";
  await produceNode(slug, id, {
    onStage: ({stage}) => update(stage === "出题" ? "设计随堂练习" : stage.includes("检") ? "检查课件内容" : "编写讲解和示例"),
    onRetry: () => update("根据检查结果修改课件"),
    onHandoff: () => {error = "本次课件未通过自动检查，可以继续生成。";},
    onDone: () => {finished = true;},
    onError: value => {error = normalizeError(value)?.summary || "课件生成失败，请重试。";},
  }, null, workspace);
  if (error || !finished) throw new Error(error || "连接中断，请重试。");
}

export function friendlyError(error: unknown) {
  const text = error instanceof Error ? error.message : "服务暂时不可用，请稍后重试。";
  if (/API Key|尚未配置|未配置模型/i.test(text)) return "请先在设置中连接一个 AI 模型。";
  if (/fetch|network|gateway/i.test(text)) return "连接暂时中断，请检查学习服务与模型连接。";
  return text;
}

export function connectDesktopReader(
  frame: HTMLIFrameElement,
  course: string,
  version: string,
  target: string,
  onPosition: (node: string | null) => void,
  onTimeout: () => void,
  onPractice?: (anchor: string) => void,
  missingLab = false,
) {
  const child = frame.contentWindow;
  const origin = window.location.origin;
  let reached = false;
  let previous: string | null = null;
  function send() {
    child?.postMessage({type: "studymate:reader-open", course, version, node: target, practice: !!onPractice, missingLab}, origin);
  }
  function receive(event: MessageEvent) {
    if (event.source !== child || event.origin !== origin) return;
    const data = event.data;
    if (!data || data.course !== course || data.version !== version) return;
    if (data.type === "studymate:reader-practice" && reached && data.node === target
      && typeof data.anchor === "string") {
      onPractice?.(data.anchor);
      return;
    }
    if (data.type !== "studymate:reader-position" || (data.node !== null && typeof data.node !== "string")) return;
    if (!reached) {
      if (data.node !== target) return;
      reached = true;
      clearInterval(retry);
      clearTimeout(timeout);
    }
    if (data.node !== previous) {
      previous = data.node;
      onPosition(data.node);
    }
  }
  const retry = window.setInterval(send, 150);
  const timeout = window.setTimeout(() => { clearInterval(retry); onTimeout(); }, 8000);
  window.addEventListener("message", receive);
  send();
  return () => {
    window.removeEventListener("message", receive);
    clearInterval(retry);
    clearTimeout(timeout);
  };
}

export function focusExportedLesson(
  frame: HTMLIFrameElement,
  target: {node_id: string; seq: number; title: string},
  lessons: {node_id: string; seq: number; title: string}[],
  onPosition: (id: string | null) => void,
  onTimeout: () => void,
) {
  const doc = frame.contentDocument;
  if (!doc) {
    onTimeout();
    return;
  }
  let openedSubject = false;
  let openedFolder = false;
  let clickedLesson = false;
  let confirmed = false;
  let previous: string | null | undefined;
  const observer = new MutationObserver(navigate);
  const timeout = window.setTimeout(() => {if (!confirmed) onTimeout();}, 8000);

  function navigate() {
    const number = doc!.querySelector(".smb-center__no")?.textContent?.match(/\d+/)?.[0];
    const title = doc!.querySelector(".smb-doc__head h1")?.textContent;
    const visible = number && title ? lessons.find(item => item.seq === Number(number) && item.title === title) : undefined;
    if (visible?.node_id === target.node_id) {
      confirmed = true;
      window.clearTimeout(timeout);
    }
    if (confirmed) {
      const id = visible?.node_id ?? null;
      if (id !== previous) {
        previous = id;
        onPosition(id);
      }
      return;
    }
    const card = doc!.querySelector<HTMLButtonElement>(`[data-proto="open-node"][data-node="${CSS.escape(target.node_id)}"]`);
    if (card && !clickedLesson) {
      clickedLesson = true;
      card.click();
    } else if (!openedSubject) {
      const subject = doc!.querySelector<HTMLButtonElement>('button[data-proto="nav-subject"]');
      if (subject) {
        openedSubject = true;
        subject.click();
      } else if (!openedFolder) {
        const folder = doc!.querySelector<HTMLButtonElement>("button.smb-fold__head");
        if (folder) {
          openedFolder = true;
          folder.click();
        }
      }
    }
  }
  observer.observe(doc, {childList: true, subtree: true});
  navigate();
  return () => {
    observer.disconnect();
    window.clearTimeout(timeout);
  };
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
    {kind: "prediction"; prediction_guide: string; comparison_guide: string; matched?: boolean} |
    (import("./types").GradeResult & {needs_review?: boolean})) | null;
};
export type PracticeQuestionData = {
  id: string;
  anchor: string;
  q: string;
  kind: "客观题" | "开放题" | "预测验证" | "交付物";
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
