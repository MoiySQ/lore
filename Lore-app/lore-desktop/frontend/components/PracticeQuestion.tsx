"use client";

import { useEffect, useState } from "react";
import { BookOpenCheck, CheckCircle2, FlaskConical, LockKeyhole } from "lucide-react";
import { usePracticeDraft } from "@/lib/usePracticeDraft";
import { usePracticeHelp } from "@/lib/usePracticeHelp";
import { api, ApiError } from "@/lib/api";
import { friendlyError, type PracticeDraft, type PracticeResult, type PracticeQuestionData } from "@/lib/learning";
import { Action, LearningError } from "./LearningUI";
import Markdown, { questionMarkdown } from "./Markdown";

type Prediction = {kind: "prediction"; prediction: string; observation: string; comparison: string; locked: boolean};

const emptyPrediction: Prediction = {kind: "prediction", prediction: "", observation: "", comparison: "", locked: false};

function readPrediction(value: string): Prediction | null {
  try {
    const data = JSON.parse(value);
    if (data?.kind === "prediction" && typeof data.locked === "boolean" &&
        [data.prediction, data.observation, data.comparison].every(field => typeof field === "string")) return data;
  } catch {
    // Older stored answers use plain text.
  }
  return null;
}

export function formatPracticeAnswer(value: string) {
  const prediction = readPrediction(value);
  return prediction ? [["预测", prediction.prediction], ["实测", prediction.observation], ["比对", prediction.comparison]]
    .filter(([, detail]) => detail.trim()).map(([label, detail]) => `${label}　${detail}`).join("\n") : value;
}

export type QuestionProgress = {draft: boolean; submitted: boolean};

export function PracticeQuestion({
  slug, nodeId, workspace, item, version, number, remoteDraft, remoteResult, outdated, onProgress, onComplete, completed,
}: {
  slug: string; nodeId: string; workspace: string | null; item: PracticeQuestionData; version: string; number: number;
  remoteDraft: PracticeDraft; remoteResult?: PracticeResult; outdated: boolean;
  onProgress: (id: string, progress: QuestionProgress) => void;
  onComplete?: (operation: string, checked: number[]) => Promise<void>;
  completed?: boolean;
}) {
  const {markHelp, usedHelp} = usePracticeHelp(slug, nodeId, workspace, version, item.id);
  const {value, result, conflict, dirty, writingDraft, busy, status, error, saving, awaitingSubmission,
    change, save, pendingLock, lockPrediction, adoptRemote, overwriteRemote, setBusy, setError, setResult} = usePracticeDraft({
    slug, nodeId, workspace, version, question: item.id, remoteDraft, remoteResult, outdated,
  });

  async function feedback() {
    if (!result || busy) return;
    setBusy(true);
    setError("");
    try {
      const feedback = await api.getPracticeFeedback(slug, nodeId, result.operation);
      setResult({...result, ...feedback});
    } catch (err) {
      setError(err instanceof ApiError && err.status === 409
        ? err.message
        : "作答已保存，暂时无法获取 AI 反馈。可以稍后重试。");
    } finally {
      setBusy(false);
    }
  }

  const [savedReview, setSavedReview] = useState<{operation: string; closed: boolean; due_on: string | null}>();
  const [savingReview, setSavingReview] = useState(false);
  async function addToReview() {
    if (!result || savingReview) return;
    setSavingReview(true);
    setError("");
    try {
      const card = await api.savePracticeReview(slug, nodeId, result.operation);
      setSavedReview({...card, operation: result.operation});
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setSavingReview(false);
    }
  }
  async function selfReview(matched: boolean) {
    if (!result || saving.current || busy) return;
    saving.current = true;
    setBusy(true);
    setError("");
    try {
      setResult(await api.reviewPrediction(slug, nodeId, result.operation, matched));
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      saving.current = false;
      setBusy(false);
    }
  }

  const review = result?.feedback;
  const reviewable = !!review && ("correct" in review ? !review.correct
    : "kind" in review ? review.matched === false
    : !review.needs_review && review.verdict !== "通过");
  const choice = item.kind === "客观题" || !!item.opts?.length;
  const prediction = item.kind === "预测验证" ? readPrediction(value) ?? {...emptyPrediction, prediction: value} : null;
  const complete = prediction
    ? prediction.locked && !!prediction.observation.trim() && !!prediction.comparison.trim()
    : !!value.trim();
  const hasDraft = !!value.trim();
  const submitted = !!result;
  useEffect(() => {onProgress(item.id, {draft: hasDraft, submitted});}, [item.id, hasDraft, submitted, onProgress]);

  function displayAnswer(text: string) {
    return choice && text !== "" ? item.opts?.[Number(text)] ?? text : formatPracticeAnswer(text);
  }
  return <section aria-label={`第 ${number} 题 · ${item.kind}`}
    className="rounded-2xl border border-[var(--border)] bg-[var(--surface-card)] p-5 outline-none sm:p-7">
    <fieldset disabled={busy && !writingDraft} className="min-w-0" onBlur={event => {
      if (!event.currentTarget.contains(event.relatedTarget) &&
          !(event.relatedTarget instanceof Element && event.relatedTarget.closest("[data-practice-command]")) &&
          dirty && !conflict && !outdated) void save(false);
    }}>
      <legend className="mb-4 flex items-center gap-2 text-sm font-semibold text-[var(--link)]">
        {prediction ? <FlaskConical size={17} aria-hidden="true"/> : <BookOpenCheck size={17} aria-hidden="true"/>}
        第 {number} 题 · {item.kind}{item.tier && ` · ${item.tier}`}
      </legend>
      <div className="mb-5 break-words border-b border-[var(--border)] pb-4 [&_p]:whitespace-pre-wrap">
        <Markdown content={questionMarkdown(item.q)}/>
      </div>
      {choice ? <div className="grid gap-2">
        {item.opts?.map((option, i) => <label key={i} className={`flex min-h-12 cursor-pointer items-center gap-3 rounded-xl border px-4 py-2 text-sm ${value === String(i) ? "border-brand bg-brand/5" : "border-[var(--border)]"}`}>
          <input type="radio" name={item.id} checked={value === String(i)} onChange={() => change(String(i))}/>
          <span className="shrink-0 font-semibold" aria-hidden="true">{i + 1}.</span>
          <span className="whitespace-pre-wrap break-words">{option}</span>
        </label>)}
      </div> : prediction ? <div className="grid min-w-0 gap-4">
        <PredictionField label="1. 预测结果" value={prediction.prediction} disabled={prediction.locked || pendingLock}
          onChange={text => change(text ? JSON.stringify({...prediction, prediction: text}) : "")}/>
        {prediction.locked ? <>
          <p role="status" className="flex items-center gap-2 text-sm text-[var(--link)]"><CheckCircle2 size={16}/>预测已锁定</p>
          <div className="grid gap-4 xl:grid-cols-2">
            <PredictionField label="2. 实测结果" value={prediction.observation}
              onChange={text => change(JSON.stringify({...prediction, observation: text}))}/>
            <PredictionField label="3. 对照与解释" value={prediction.comparison}
              onChange={text => change(JSON.stringify({...prediction, comparison: text}))}/>
          </div>
        </> : <Action tone="subtle" className="justify-self-start" busy={pendingLock || (busy && !writingDraft)}
          data-practice-command disabled={!!conflict || outdated || !prediction.prediction.trim()}
          onClick={() => lockPrediction(JSON.stringify({...prediction, locked: true}))}>
          <LockKeyhole size={16} aria-hidden="true"/>锁定预测
        </Action>}
      </div> : <label className="grid gap-2 text-sm font-medium">
        {item.kind === "运行结果" ? "只粘贴程序运行结果，保留空格和大小写" : item.kind === "交付物" ? "提交记录" : `第 ${number} 题答案`}
        <textarea value={value} maxLength={20000} onChange={e => change(e.target.value)}
          className="min-h-36 w-full rounded-xl border border-[var(--border)] bg-[var(--surface-subtle)] p-3 text-base font-normal leading-7" rows={5}/>
      </label>}
    </fieldset>
    {item.hint && <details className="mt-3 text-sm" onToggle={event => {if (event.currentTarget.open) markHelp();}}>
      <summary className="cursor-pointer text-[var(--link)]">查看提示</summary>
      <Markdown content={item.hint}/>
    </details>}
    {item.sample_code && <details className="mt-3 text-sm" onToggle={event => {if (event.currentTarget.open) markHelp();}}>
      <summary className="cursor-pointer text-[var(--link)]">查看示例代码</summary>
      <pre className="mt-2 overflow-auto rounded-lg bg-[var(--surface-subtle)] p-3"><code>{item.sample_code}</code></pre>
    </details>}
    <div className="mt-3 flex flex-wrap gap-2" data-practice-command>
      <Action busy={busy} disabled={(!complete && !awaitingSubmission) || !!conflict || outdated} onClick={() => void save(true, undefined, undefined, usedHelp())}>
        {awaitingSubmission && !busy ? "重试提交" : "提交答案"}
      </Action>
      <Action tone="subtle" disabled={!dirty || busy || !!conflict || outdated || awaitingSubmission} onClick={() => void save(false)}>保存草稿</Action>
    </div>
    {conflict && <div role="status" className="mt-3 space-y-2 rounded-lg bg-[var(--muted)] p-3 text-sm">
      <p>另一端修改了草稿。</p>
      <p className="whitespace-pre-wrap break-words">当前输入　{displayAnswer(value) || "空白"}</p>
      <p className="whitespace-pre-wrap break-words">另一端　{displayAnswer(conflict.value) || "空白"}</p>
      <div className="flex flex-wrap gap-2">
        <Action tone="subtle" disabled={busy} onClick={adoptRemote}>使用另一端</Action>
        <Action tone="subtle" disabled={busy || outdated} onClick={overwriteRemote}>保存当前输入</Action>
      </div>
    </div>}
    {(dirty || status || awaitingSubmission) && <p role="status" className="mt-2 text-xs opacity-75">
      {awaitingSubmission ? (busy ? "正在确认提交记录" : "提交尚未确认")
        : writingDraft ? "正在保存草稿" : dirty ? "草稿尚未写入本机学习记录" : status}
    </p>}
    {error && <p role="alert" className="mt-2 text-sm text-danger">{error}</p>}
    {result && <div className="mt-3 space-y-2 rounded-lg bg-[var(--muted)] p-3 text-sm">
      <p className="whitespace-pre-wrap break-words">上次提交　{displayAnswer(result.answer)}</p>
      {review && "correct" in review && <div role="status">
        {"expected_output" in review
          ? review.correct ? <p>运行结果正确</p> : <><p>输出不一致，请对照预期结果</p><pre className="overflow-auto">{review.expected_output}</pre></>
          : <p>{review.correct ? "回答正确" : "再试一次"} · 正确答案　{item.opts?.[review.option]}</p>}
        {review.explanation && <p className="mt-2">{review.explanation}</p>}
      </div>}
      {review && "kind" in review && <div className="space-y-3" aria-label="预测验证反馈">
        {review.prediction_guide && <div><h3 className="font-medium">预期与前提</h3><Markdown content={review.prediction_guide}/></div>}
        {review.comparison_guide && <div><h3 className="font-medium">比对标准</h3><Markdown content={review.comparison_guide}/></div>}
        {typeof review.matched === "boolean" ? <p role="status">自评 · {review.matched ? "已对上或能解释差异" : "需要复习"}</p> :
          <div className="flex flex-wrap gap-2">
            <Action tone="subtle" disabled={outdated || busy} onClick={() => void selfReview(true)}>已对上或能解释差异</Action>
            <Action tone="subtle" disabled={outdated || busy} onClick={() => void selfReview(false)}>需要复习</Action>
          </div>}
      </div>}
      {review && "verdict" in review && <div role="status">
        <p>AI 建议 · {review.needs_review ? "需要复核" : review.verdict}</p>
        {review.comment && <p className="mt-2">{review.comment}</p>}
        {!!review.criteria_checks?.length && <ul className="mt-2 space-y-2">
          {review.criteria_checks.map((check, i) => <li key={i}>
            <p>{check.criterion} · {check.met ? "有原文依据" : "待补充"}</p>
            {check.quote && <blockquote className="border-l-2 border-[var(--border)] pl-2">我的原句「{check.quote}」</blockquote>}
          </li>)}
        </ul>}
        {!!review.missing.length && <ul className="mt-2 list-disc pl-5">{review.missing.map((line, i) => <li key={i}>{line}</li>)}</ul>}
      </div>}
      {item.checkpoint && result.reference && onComplete && <CheckpointReview key={result.operation}
        result={result} disabled={outdated || busy} completed={completed} onComplete={onComplete}/>}
      {result.reference && (!item.checkpoint || !onComplete) && <details className="rounded-lg border border-[var(--border)] p-3">
        <summary className="cursor-pointer text-[var(--link)]">参考答案与评分要点</summary>
        {result.reference.answer && <div className="mt-2"><Markdown content={result.reference.answer}/></div>}
        {result.reference.criteria && <div className="mt-2 whitespace-pre-wrap break-words">{result.reference.criteria}</div>}
      </details>}
      {reviewable && <Action tone="subtle" busy={savingReview} disabled={outdated || savedReview?.operation === result.operation}
        onClick={() => void addToReview()}>{savedReview?.operation === result.operation ? (savedReview.closed ? "复习卡已关闭" : savedReview.due_on ? "已加入概念本" : "复习已完成") : "加入概念本"}</Action>}
      {!review && item.kind === "开放题" && <Action tone="subtle" busy={busy} disabled={outdated} onClick={() => void feedback()}>获取 AI 反馈</Action>}
    </div>}
  </section>;
}


function CheckpointReview({result, disabled, completed, onComplete}: {
  result: PracticeResult; disabled: boolean; completed?: boolean;
  onComplete: (operation: string, checked: number[]) => Promise<void>;
}) {
  const criteria = [...new Set(result.reference?.criteria.split(/\r?\n/).map(line => line.trim()).filter(Boolean))];
  const [checked, setChecked] = useState<number[]>([]);
  const [pending, setPending] = useState(false);
  const [error, setError] = useState("");

  async function confirm() {
    setPending(true);
    setError("");
    try {
      await onComplete(result.operation, checked);
    } catch (err) {
      setError(friendlyError(err));
    } finally {
      setPending(false);
    }
  }

  return <div className="space-y-3 rounded-xl border bg-[var(--surface-card)] p-4">
    <details>
      <summary className="cursor-pointer text-[var(--link)]">查看参考成果</summary>
      <div className="mt-2"><Markdown content={result.reference?.answer ?? ""}/></div>
    </details>
    <fieldset disabled={disabled || pending || completed} className="space-y-2">
      <legend className="mb-2 font-medium">对照自己的提交逐项自查</legend>
      {criteria.map((line, index) => <label key={line} className="flex items-start gap-2">
        <input className="mt-1" type="checkbox" checked={completed || checked.includes(index)}
          onChange={event => {
            const selected = event.target.checked;
            setChecked(items => selected ? [...items, index] : items.filter(item => item !== index));
          }}/>
        <span className="min-w-0 break-words">{line}</span>
      </label>)}
    </fieldset>
    {completed ? <p role="status">独立验收已记录 · 学习者自查</p> :
      <Action busy={pending} disabled={disabled || criteria.length < 2 || checked.length !== criteria.length}
        onClick={() => void confirm()}>确认自查并完成本课</Action>}
    <LearningError text={error}/>
  </div>;
}

function PredictionField({label, value, disabled, onChange}: {
  label: string; value: string; disabled?: boolean; onChange: (value: string) => void;
}) {
  return <label className="grid min-w-0 gap-2 text-sm font-semibold">
    {label}
    <textarea value={value} disabled={disabled} rows={4} maxLength={4000} onChange={event => onChange(event.target.value)}
      className="min-h-28 w-full rounded-xl border border-[var(--border)] bg-[var(--surface-subtle)] p-3 text-base font-normal leading-7"/>
  </label>;
}
