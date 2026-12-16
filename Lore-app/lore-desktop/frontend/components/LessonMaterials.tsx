"use client";

import {useEffect, useState} from "react";
import Link from "next/link";
import {api} from "@/lib/api";
import {COURSE_CREATE_URL, courseURL, lessonURL, practiceURL, type LessonTarget} from "@/lib/courseRoutes";
import {friendlyError, prepareLesson} from "@/lib/learning";
import type {LessonMaterials} from "@/lib/types";
import {useStudio} from "./CourseStudio";
import {Action, ActionLink, LearningError} from "./LearningUI";
import {useRuntime} from "./Runtime";

export function LessonAction({target, label, showLinks = true}: {
  target: LessonTarget; label?: string; showLinks?: boolean;
}) {
  const {shared} = useRuntime();
  const studio = useStudio();
  const {slug, id, workspace} = target;
  const job = studio?.job;
  const isTargetJob = job?.course?.target.slug === slug && job?.course?.target.id === id;
  const active = isTargetJob && studio?.busy;
  const jobStatus = isTargetJob ? job?.status : undefined;
  const [materials, setMaterials] = useState<LessonMaterials>();
  const [attempt, retry] = useState(0);
  const [loading, setLoading] = useState(true);
  const [working, setWorking] = useState("");
  const [error, setError] = useState("");
  useEffect(() => {
    let current = true;
    setLoading(true);
    setError("");
    api.getLessonMaterials(slug, id, workspace).then(result => {
      if (current) setMaterials(result);
    }).catch(err => {if (current) setError(friendlyError(err));})
      .finally(() => {if (current) setLoading(false);});
    return () => {current = false;};
  }, [slug, id, workspace, attempt, jobStatus]);

  async function generate() {
    if (working || active) return;
    setWorking("正在提交");
    setError("");
    try {
      if (shared && studio) await studio.prepare(target);
      else {
        await prepareLesson(target, setWorking);
        retry(value => value + 1);
      }
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setWorking("");
    }
  }

  if (loading && !materials) return <p role="status" className="py-2 text-sm opacity-70">正在读取课时材料…</p>;
  const ready = materials?.availability.state === "ready";
  const controls = <div className="flex flex-wrap items-center gap-2">
    {showLinks && ready && materials?.readable && <ActionLink href={lessonURL(target)}>{label || "打开课件"}</ActionLink>}
    {showLinks && ready && materials?.has_quiz && materials.checkpoint_anchor &&
      <ActionLink tone="subtle" href={practiceURL(target, undefined, materials.checkpoint_anchor)}>节点验收</ActionLink>}
    {active && <ActionLink tone="subtle" href={COURSE_CREATE_URL}>查看生成进度</ActionLink>}
    {materials && !ready && !active && (jobStatus === "failed" || jobStatus === "cancelled"
      ? <ActionLink tone="subtle" href={COURSE_CREATE_URL}>查看准备任务</ActionLink>
      : materials.previous
      ? <Link className="text-sm text-[var(--link)] underline" href={courseURL(slug, workspace, materials.previous.id)}>
          先准备「{materials.previous.title}」
        </Link>
      : <Action tone="subtle" busy={!!working} onClick={() => void generate()}>
          {working || "准备这节课"}
        </Action>)}
    {!materials && error && <Action tone="subtle" onClick={() => retry(value => value + 1)}>重新读取材料</Action>}
  </div>;
  if (ready && !showLinks) return null;
  return <div className="mb-5 space-y-2">
    {controls}
    <LearningError text={error}/>
  </div>;
}
