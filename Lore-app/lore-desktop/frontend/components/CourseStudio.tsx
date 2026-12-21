"use client";

import { createContext, useContext, useRef, useState, type Dispatch, type ReactNode, type SetStateAction } from "react";
import { api } from "@/lib/api";
import { activeCourseJob as active, useCourseJobPolling } from "@/lib/useCourseJobPolling";
import { useWorkspace } from "@/lib/workspace";
import { friendlyError, prepareLesson, type CourseBrief, type CourseTurn, type CourseJob, type CourseJobCourse } from "@/lib/learning";
import type { ActiveProvider } from "@/lib/types";
import { useRuntime } from "./Runtime";

type Job = Pick<CourseJob, "stage" | "error"> & Partial<Omit<CourseJob, "stage" | "error">>;
type CourseDraft = {goal: string; webSearch: boolean; allLessons: boolean; budgetUsd?: number; model?: ActiveProvider;
  turns: CourseTurn[]; brief?: CourseBrief; answer: string; interviewError?: string};
type Studio = {
  draft: CourseDraft; setDraft: Dispatch<SetStateAction<CourseDraft>>;
  job: Job | null; busy: boolean; reset: () => void;
  persistentJobs: boolean;
  asking: boolean; ask: (model: ActiveProvider, answer?: string, initialGoal?: string) => Promise<void>;
  start: (model: ActiveProvider, resume?: CourseJobCourse) => Promise<void>;
  retry: (id?: string, model?: ActiveProvider, budgetUsd?: number) => Promise<void>;
  cancel: () => Promise<void>;
  prepare: (target: import("@/lib/learning").LessonTarget) => Promise<void>;
};
const Context = createContext<Studio | null>(null);
export const useStudio = () => useContext(Context)!;

export function CourseStudio({children}: {children: ReactNode}) {
  const {activeWorkspace, refreshSubjects, refreshSessions} = useWorkspace();
  const {shared, capabilities} = useRuntime();
  const persistentJobs = capabilities?.courseJobs ?? shared;
  const [draft, setDraft] = useState<CourseDraft>({goal: "", webSearch: true, allLessons: false, turns: [], answer: ""});
  const [asking, setAsking] = useState(false);
  const [job, setJob] = useState<Job | null>(null);
  const [networkError, setNetworkError] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const lock = useRef(false);
  const revision = useRef(0);
  const latest = useRef<CourseJob | null>(null);
  const dismissed = useRef<string | undefined>(undefined);
  const request = useRef<{id: string; input: string} | null>(null);
  const busy = submitting || (!!job && (job.status ? active(job.status) : !job.ready && !job.error));
  const reset = () => {
    if (busy || lock.current) return;
    dismissed.current = job?.id;
    setNetworkError("");
    setJob(null);
  };

  function receive(result: CourseJob | null) {
    const previous = latest.current;
    latest.current = result;
    if (!result) {
      if (previous) setJob(null);
      return;
    }
    if (result.ready && result.started) {
      // The service returns the job that was opened in the learning runtime.
      // That job may have a different ID from the stale card currently shown
      // in the studio, so the opened result is an acknowledgement to clear
      // the whole task view. Polling guards revision changes before reaching
      // this handler, which prevents an old response from hiding a new job.
      setJob(null);
      return;
    }
    if (dismissed.current === result.id && !active(result.status)) return;
    if (active(result.status)) dismissed.current = undefined;
    if (previous?.id !== result.id || previous.status !== result.status || previous.stage !== result.stage ||
        previous.course?.target.slug !== result.course?.target.slug || previous.error !== result.error ||
        previous.milestone !== result.milestone || previous.completed_lessons !== result.completed_lessons ||
        JSON.stringify(previous.checkpoint) !== JSON.stringify(result.checkpoint) ||
        previous.budget_usd !== result.budget_usd ||
        JSON.stringify(previous.metrics) !== JSON.stringify(result.metrics)) {
      setJob(result);
      if ((result.ready && (!previous?.ready || previous.id !== result.id)) ||
          (result.completed_lessons && result.completed_lessons !== previous?.completed_lessons)) void refreshSubjects();
    }
  }
  const pollUnavailable = useCourseJobPolling(persistentJobs, revision, lock, latest, receive);

  async function submitRemote(send: () => Promise<CourseJob>, showError = true) {
    if (lock.current) return;
    lock.current = true;
    revision.current++;
    setSubmitting(true);
    setNetworkError("");
    try {
      const result = await send();
      dismissed.current = undefined;
      latest.current = null;
      receive(result);
      // Restart polling promptly after a local submission, even after a long idle period.
      window.dispatchEvent(new Event("lore-course-job"));
    } catch (err) {
      if (!showError) throw err;
      setNetworkError(friendlyError(err));
    } finally {
      lock.current = false;
      setSubmitting(false);
    }
  }

  async function retry(requestedJob?: string, model?: ActiveProvider, budgetUsd?: number) {
    const id = requestedJob ?? job?.id;
    if (persistentJobs && id) await submitRemote(() => api.retryCourseJob(id, model, budgetUsd), !requestedJob);
    else if (job?.course) await start(undefined, job.course);
  }

  async function ask(model: ActiveProvider, answer = draft.answer, initialGoal?: string) {
    const goal = initialGoal ?? draft.goal.trim();
    if (asking || busy || !goal || (draft.brief && !answer.trim())) return;
    const turns = draft.brief ? [...draft.turns, {question: draft.brief.question, answer: answer.trim()}] : [];
    setAsking(true);
    setDraft(current => ({...current, goal, model, answer, interviewError: undefined}));
    try {
      // Keep a rolling summary as the canonical context once the server-side turn
      // limit is reached. Sending only the newest answer would drop earlier
      // constraints after a long correction chain.
      const interviewGoal = draft.brief?.summary ?? goal;
      // Once the brief is ready, its summary already contains all earlier
      // answers. Send only the new supplement so the next summary does not
      // duplicate the completed interview history.
      const interviewTurns = draft.brief && !draft.brief.question
        ? [{question: "", answer: answer.trim()}]
        : turns.length > 12 ? turns.slice(-12) : turns;
      const brief = await api.interviewCourse(interviewGoal, "自动判断", interviewTurns, model);
      setDraft(current => ({...current, turns, brief, answer: ""}));
    } catch (err) {
      setDraft(current => ({...current, interviewError: friendlyError(err)}));
    } finally {
      setAsking(false);
    }
  }

  async function start(model?: ActiveProvider, resume?: CourseJobCourse) {
    const {goal, webSearch, allLessons, brief} = draft;
    const level = brief?.level ?? "自动判断";
    const input = (brief?.summary ?? goal).trim();
    if (lock.current || (!resume && !input)) return;
    if (persistentJobs) {
      const key = JSON.stringify([input, level, webSearch, allLessons, model, brief?.contract, draft.budgetUsd ?? null]);
      if (request.current?.input !== key) {
        request.current = {id: crypto.randomUUID(), input: key};
      }
      const id = request.current.id;
      await submitRemote(async () => {
        const result = await api.createCourseJob(id, input, level, webSearch, allLessons, model, "自动", brief?.contract, draft.budgetUsd);
        request.current = null;
        setDraft(current => ({...current, goal: "", turns: [], brief: undefined, answer: ""}));
        return result;
      });
      return;
    }
    lock.current = true;
    let course = resume;
    const update = (stage: string) => setJob({course, stage, error:""});
    try {
      if (!course) {
        update(webSearch ? "搜索资料并规划课程路线" : "规划课程路线");
        const {summary, curriculum} = await api.learn(input, level, activeWorkspace, webSearch, "自动", brief?.contract);
        const first = curriculum.nodes[0];
        course = {name: summary.name, lessons: curriculum.nodes.map(n => n.title),
          target: {slug: summary.slug, id: first.id, title: first.title, workspace: activeWorkspace}};
        void refreshSubjects();
      }
      update("准备第一课");
      await prepareLesson(course.target, update);
      setJob({course, stage: "第一课已准备好", error:"", ready:true});
    } catch (err) {
      setJob({course, stage:course ? "课程已保存，第一课尚未完成" : "暂时无法开课", error:friendlyError(err)});
    } finally {
      lock.current = false;
      void refreshSessions();
    }
  }
  async function cancel() {
    if (job?.id && window.confirm("停止生成？已完成的材料会保留，进行中的模型调用可能已计费。")) {
      const id = job.id;
      await submitRemote(() => api.cancelCourseJob(id));
    }
  }
  const lessonRequest = useRef<{id: string; slug: string; node: string} | null>(null);
  async function prepare(target: import("@/lib/learning").LessonTarget) {
    const previous = lessonRequest.current;
    const id = previous?.slug === target.slug && previous.node === target.id ? previous.id : crypto.randomUUID();
    lessonRequest.current = {id, slug: target.slug, node: target.id};
    await submitRemote(async () => {
      const result = await api.createLessonJob(id, target.slug, target.id);
      if (lessonRequest.current?.id === id) lessonRequest.current = null;
      return result;
    }, false);
  }
  const visible = submitting ? {...job, stage: "正在提交开课任务", error: "", ready: false}
    : networkError
    ? {...job, stage: job?.stage || "暂时无法开课", error: networkError}
    : pollUnavailable && job ? {...job, error: "暂时连不上学习服务，生成可能仍在进行。"} : job;
  return <Context.Provider value={{job: visible, busy, reset, start, retry, cancel, prepare, draft, setDraft, persistentJobs, ask, asking}}>
    {children}
  </Context.Provider>;
}
