"use client";

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { defaultUrlTransform } from "react-markdown";
import type { Parent, Root, RootContent } from "mdast";
import Link from "next/link";
import { ArrowUpRight, CheckCircle2, ClipboardList, Lightbulb, TriangleAlert } from "lucide-react";
import type { GlossaryEntry, LessonReading, LessonSignal } from "@/lib/types";
import type { CourseEnvironment, EmbeddedTool } from "@/lib/learning";
import { api } from "@/lib/api";
import { usePracticeHelp } from "@/lib/usePracticeHelp";
import { openCourseSource } from "@/lib/learning";
import { Action } from "./LearningUI";
import { LessonFlow } from "./LessonFlow";
import Markdown, { questionMarkdown } from "./Markdown";

type Block = {kind: "markdown"; text: string} | {kind: "directive"; name: string; label: string; text: string};

function flowSource(svg: string | undefined) {
  const payload = svg?.match(/^<svg[^>]*>\s*<desc>lore-flow:([A-Za-z0-9+/]+={0,2})<\/desc>/)?.[1];
  if (!payload) return;
  try {
    return new TextDecoder("utf-8", {fatal: true}).decode(Uint8Array.from(atob(payload), char => char.charCodeAt(0)));
  } catch {
    return;
  }
}

function lessonSections(source: string) {
  const lines = source.replace(/^---\r?\n[\s\S]*?\r?\n---(?:\r?\n|$)/, "").split(/\r?\n/);
  const sections: {title: string; blocks: Block[]}[] = [{title: "", blocks: []}];
  let section = sections[0];
  let buffer: string[] = [];
  let fence = "";
  const flush = () => {
    const text = buffer.join("\n").trimEnd();
    if (text.trim()) section.blocks.push({kind: "markdown", text});
    buffer = [];
  };
  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const marker = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(line);
    if (marker) {
      if (!fence) fence = marker[1];
      else if (marker[1][0] === fence[0] && marker[1].length >= fence.length && !marker[2].trim()) fence = "";
      buffer.push(line);
      continue;
    }
    const heading = !fence && /^##\s+(.+)$/.exec(line);
    if (heading) {
      flush();
      section = {title: heading[1].replace(/\s+#+\s*$/, ""), blocks: []};
      sections.push(section);
      continue;
    }
    const directive = !fence && /^::: (quiz|practice|code|tip|warn|note|figure|svg|flow|resources|related|environment|plugin)(?:\s+(.*))?$/.exec(line);
    if (directive) {
      let end = i + 1;
      let innerFence = "";
      for (; end < lines.length; end++) {
        if (!innerFence && /^:::\s*$/.test(lines[end])) break;
        const code = /^ {0,3}(`{3,}|~{3,})(.*)$/.exec(lines[end]);
        if (!code) continue;
        if (!innerFence) innerFence = code[1];
        else if (code[1][0] === innerFence[0] && code[1].length >= innerFence.length && !code[2].trim()) innerFence = "";
      }
      if (end < lines.length) {
        flush();
        section.blocks.push({kind: "directive", name: directive[1], label: directive[2] ?? "", text: lines.slice(i + 1, end).join("\n")});
        i = end;
        continue;
      }
    }
    buffer.push(line);
  }
  flush();
  return sections;
}

function sectionLinks(titles: string[]) {
  const targets = new Map<string, string>();
  titles.forEach((title, index) => {
    if (!title) return;
    const id = `#lesson-section-${index}`;
    for (const key of new Set([title.trim(), title.trim().replace(/\s+/g, "-")])) {
      targets.set(key, targets.has(key) ? "" : id);
    }
  });
  function resolve(fragment: string) {
    try {
      const key = decodeURIComponent(fragment.slice(1));
      const index = /^lesson-section-(\d+)$/.exec(key)?.[1];
      return index && titles[Number(index)] ? fragment : targets.get(key) ?? "";
    } catch { return ""; }
  }
  // Only transform prose. Leave code, links, heading labels and ambiguous quotes intact.
  function visit(parent: Parent) {
    parent.children = parent.children.flatMap((child): RootContent[] => {
      if (child.type !== "text") {
        if ("children" in child && !["link", "linkReference", "heading"].includes(child.type)) visit(child);
        return [child];
      }
      const nodes: RootContent[] = [];
      let cursor = 0;
      for (const match of child.value.matchAll(/“([^”\n]+)”|「([^」\n]+)」/g)) {
        const title = match[1] ?? match[2];
        const url = targets.get(title);
        if (!url) continue;
        nodes.push({type: "text", value: child.value.slice(cursor, match.index + 1)},
          {type: "link", url, children: [{type: "text", value: title}]});
        cursor = match.index + match[0].length - 1;
      }
      return nodes.length ? [...nodes, {type: "text", value: child.value.slice(cursor)}] : [child];
    });
  }
  return {resolve, plugin: () => (tree: Root) => visit(tree)};
}

function glossaryLinks(entries: GlossaryEntry[]) {
  const candidates = entries.flatMap(entry => [
    {text: entry.term, entry},
    ...entry.aliases.map(alias => ({text: alias, entry})),
  ]).filter(item => item.text.trim().length >= 2)
    .sort((a, b) => b.text.length - a.text.length);
  function visit(parent: Parent) {
    parent.children = parent.children.flatMap((child): RootContent[] => {
      if (child.type !== "text") {
        // Code, links and headings are deliberately left untouched. This keeps
        // copyable commands and anchors stable while terms in prose are marked.
        if ("children" in child && !["link", "linkReference", "heading", "inlineCode", "code"].includes(child.type)) {
          visit(child);
        }
        return [child];
      }
      const nodes: RootContent[] = [];
      let cursor = 0;
      const source = child.value;
      while (cursor < source.length) {
        let matchIndex = -1;
        let match: {text: string; entry: GlossaryEntry} | undefined;
        for (const candidate of candidates) {
          const index = source.indexOf(candidate.text, cursor);
          if (index >= 0 && (matchIndex < 0 || index < matchIndex ||
              (index === matchIndex && candidate.text.length > (match?.text.length ?? 0)))) {
            matchIndex = index;
            match = candidate;
          }
        }
        if (!match || matchIndex < 0) break;
        if (matchIndex > cursor) nodes.push({type: "text", value: source.slice(cursor, matchIndex)});
        nodes.push({
          type: "link",
          url: `#term:${encodeURIComponent(match.entry.term)}`,
          title: match.entry.short_definition,
          children: [{type: "text", value: match.text}],
        });
        cursor = matchIndex + match.text.length;
      }
      if (!nodes.length) return [child];
      if (cursor < source.length) nodes.push({type: "text", value: source.slice(cursor)});
      return nodes;
    });
  }
  return () => (tree: Root) => visit(tree);
}

function GlossaryTerm({entry, children}: {entry: GlossaryEntry; children: ReactNode}) {
  const [open, setOpen] = useState(false);
  const tooltipId = useId();
  return <span className="group relative inline-flex align-baseline">
    <button type="button" className="cursor-help rounded-sm text-left text-[var(--link)] underline decoration-dotted underline-offset-4 focus-visible:outline-2 focus-visible:outline-offset-2"
      aria-expanded={open} aria-describedby={open ? tooltipId : undefined}
      aria-label={`${entry.term}：${entry.short_definition}`}
      onClick={() => setOpen(value => !value)}
      onKeyDown={event => {if (event.key === "Escape") setOpen(false);}}>
      {children}
    </button>
    <span id={tooltipId} role="tooltip" className={`pointer-events-none invisible absolute bottom-full left-1/2 z-30 mb-2 w-64 -translate-x-1/2 rounded-lg border bg-[var(--surface-card)] p-3 text-left text-xs leading-5 text-[var(--foreground)] shadow-lg transition-opacity ${open ? "visible opacity-100" : "opacity-0 group-hover:visible group-hover:opacity-100 group-focus-within:visible group-focus-within:opacity-100"}`}>
      <strong className="mb-1 block">{entry.term}</strong>
      {entry.short_definition}
      {entry.aliases.length > 0 && <span className="mt-1 block text-secondary">别名：{entry.aliases.join("、")}</span>}
    </span>
  </span>;
}

function jumpTo(id: string) {
  const target = document.getElementById(id.slice(1));
  target?.scrollIntoView({block: "start"});
  target?.focus({preventScroll: true});
}

function output(value: string) {
  return value.replace(/\r\n?/g, "\n").replace(/\n+$/, "");
}

function EnvironmentCards({items, target}: {items: CourseEnvironment[]; target?: ReaderTarget}) {
  const [current, setCurrent] = useState(items);
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  useEffect(() => setCurrent(items), [items]);
  if (!current.length) return null;
  const labels: Record<string, string> = {
    ready: "运行中", configured: "已配置", starting: "启动中", planned: "待生成", completed: "已完成",
    offline: "未运行", error: "异常", external: "需自备环境",
  };
  async function environmentAction(action: "provision" | "start" | "health" | "stop", item: CourseEnvironment) {
    if (!target) return;
    setBusy(`${item.id}:${action}`);
    setError("");
    try {
      const updated = action === "provision"
        ? await api.provisionCourseEnvironment(target.slug, item.id, target.workspace)
        : action === "start"
          ? await api.startCourseEnvironment(target.slug, item.id, target.workspace)
          : action === "health"
            ? await api.healthCourseEnvironment(target.slug, item.id, target.workspace)
            : await api.stopCourseEnvironment(target.slug, item.id, target.workspace);
      setCurrent(value => value.map(entry => entry.id === item.id ? updated : entry));
    } catch (err) {
      setError(err instanceof Error ? err.message : "环境操作失败。");
    } finally {
      setBusy("");
    }
  }
  return <section className="mb-4 space-y-2 rounded-xl border bg-[var(--surface-subtle)] p-3" aria-label="课程配套环境">
    <h2 className="text-sm font-semibold">课程配套环境</h2>
    {error && <p role="alert" className="text-xs text-red-600">{error}</p>}
    <div className="grid gap-2 sm:grid-cols-2">
      {current.map(item => <div key={item.id} className="rounded-lg border bg-[var(--surface-card)] p-3 text-sm">
        <div className="flex items-center justify-between gap-2">
          <strong>{item.name}</strong><span className="text-xs text-secondary">{labels[item.status] ?? item.status}</span>
        </div>
        <p className="mt-1 text-secondary">{item.purpose}</p>
        {item.runtime && <p className="mt-1 text-xs text-secondary">运行时 · {item.runtime}</p>}
        {item.can_open && item.entry_url
          ? <a href={item.entry_url} className="mt-2 inline-flex text-[var(--link)] hover:underline"
              onClick={event => {event.preventDefault(); openCourseSource(new URL(item.entry_url!));}}>
              打开环境 <ArrowUpRight size={14} className="ml-1" aria-hidden="true"/>
            </a>
          : (item.external || item.kind === "external" || item.kind === "generic")
            ? <p className="mt-2 text-xs text-secondary">该环境不由 Lore 安装或启动；请按下面的步骤自行准备并验证。</p>
          : item.entry_path
            ? <p className="mt-2 text-xs text-secondary">工作区入口 · {item.entry_path}</p>
            : <p className="mt-2 text-xs text-secondary">课程环境会在需要时启动</p>}
        {(item.external || item.kind === "external" || item.kind === "generic") && (
          <div className="mt-2 space-y-1 text-xs text-secondary">
            {item.setup.length > 0 && <div><span className="font-medium text-primary">前置准备</span>
              <ol className="mt-1 list-decimal space-y-0.5 pl-4">{item.setup.map((step, i) => <li key={i}>{step}</li>)}</ol></div>}
            {item.verify.length > 0 && <div><span className="font-medium text-primary">自检</span>
              <ol className="mt-1 list-decimal space-y-0.5 pl-4">{item.verify.map((step, i) => <li key={i}>{step}</li>)}</ol></div>}
            {item.cleanup.length > 0 && <div><span className="font-medium text-primary">完成后清理</span>
              <ol className="mt-1 list-decimal space-y-0.5 pl-4">{item.cleanup.map((step, i) => <li key={i}>{step}</li>)}</ol></div>}
          </div>
        )}
        {target && !(item.external || item.kind === "external" || item.kind === "generic") && <div className="mt-2 flex flex-wrap gap-2 text-xs">
          {item.actions?.provision && <button type="button" className="text-[var(--link)] disabled:opacity-50"
            disabled={!!busy} onClick={() => void environmentAction("provision", item)}>创建</button>}
          {item.actions?.start && <button type="button" className="text-[var(--link)] disabled:opacity-50"
            disabled={!!busy} onClick={() => void environmentAction("start", item)}>启动</button>}
          {item.actions?.health && <button type="button" className="text-[var(--link)] disabled:opacity-50"
            disabled={!!busy} onClick={() => void environmentAction("health", item)}>检查</button>}
          {item.actions?.stop && <button type="button" className="text-[var(--link)] disabled:opacity-50"
            disabled={!!busy} onClick={() => void environmentAction("stop", item)}>停止</button>}
        </div>}
        {item.warnings.map(warning => <p key={warning} className="mt-1 text-xs text-amber-700">{warning}</p>)}
      </div>)}
    </div>
  </section>;
}

type SaveAnswer = (question: string, value: string, assisted: boolean, operation: string) => Promise<void>;

type ReaderTarget = {slug: string; node: string; workspace?: string | null};

function EmbeddedRunner({tool, target, initialCode}: {tool: EmbeddedTool; target?: ReaderTarget; initialCode?: string}) {
  const [code, setCode] = useState(initialCode || "# 在这里编写代码\nprint(2 + 3)");
  const [language, setLanguage] = useState("python");
  const [values, setValues] = useState<Record<string, string>>({});
  const [result, setResult] = useState<Record<string, unknown> | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const id = useId();
  if (!target) return null;
  if (tool.available === false) {
    return <section className="my-4 rounded-xl border border-dashed bg-[var(--surface-subtle)] px-4 py-3">
      <p className="font-semibold">{tool.title}</p>
      <p className="mt-1 text-sm text-secondary">{tool.disabled_reason ?? "运行能力暂不可用"}。课件内容仍可继续阅读。</p>
    </section>;
  }
  const properties = (tool.ui?.input_schema?.properties ?? {}) as Record<string, {type?: string; title?: string}>;
  const isCode = tool.mode === "code_runner";
  const isForm = tool.mode === "form";
  if (!isCode && !isForm) {
    return <section className="my-4 rounded-xl border border-dashed bg-[var(--surface-subtle)] px-4 py-3">
      <p className="font-semibold">{tool.title}</p>
      <p className="mt-1 text-sm text-secondary">此练习组件当前只显示占位信息，待界面适配后启用。</p>
    </section>;
  }
  const setValue = (key: string, value: string) => setValues(current => ({...current, [key]: value}));
  async function execute() {
    if (!target) return;
    setBusy(true);
    setError("");
    setResult(null);
    try {
      const inputs = isCode ? {code, language} : values;
      const response = await api.runLessonPlugin(target.slug, target.node, tool.id, inputs, target.workspace);
      setResult(response.result);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "代码运行失败。");
    } finally {
      setBusy(false);
    }
  }
  return <section className="my-4 min-w-0 overflow-hidden rounded-xl border bg-[var(--surface-card)]">
    <header className="flex flex-wrap items-center justify-between gap-3 border-b px-4 py-3">
      <div><label htmlFor={id} className="font-semibold">{tool.title}</label>
        <p className="mt-1 text-xs text-secondary">支持 Python、JavaScript、TypeScript、Bash 基础示例</p></div>
      <Action busy={busy} disabled={busy || (isCode ? !code.trim() : false)} onClick={() => void execute()}>{tool.ui?.action || "运行"}</Action>
    </header>
    {isCode ? <div>
      <label className="flex items-center gap-2 border-b bg-[var(--surface-subtle)] px-4 py-2 text-xs text-secondary">
        <span>语言</span>
        <select value={language} onChange={event => setLanguage(event.target.value)}
          className="rounded border bg-[var(--surface-card)] px-2 py-1 text-[var(--foreground)]">
          <option value="python">Python</option>
          <option value="javascript">JavaScript</option>
          <option value="typescript">TypeScript</option>
          <option value="bash">Bash</option>
        </select>
      </label>
      <textarea id={id} value={code} onChange={event => setCode(event.target.value)} maxLength={4000}
        spellCheck={false} className="block min-h-36 w-full resize-y bg-[var(--surface-subtle)] p-4 font-mono text-sm leading-6 focus-visible:outline-2"/>
    </div>
      : <div className="grid gap-3 p-4 sm:grid-cols-2">{Object.entries(properties).map(([key, field]) =>
        <label key={key} className="text-sm">{field.title || key}
          <input value={values[key] || ""} onChange={event => setValue(key, event.target.value)}
            className="mt-1 block w-full rounded border bg-[var(--surface-subtle)] px-3 py-2"/>
        </label>)}</div>}
    <div className="border-t px-4 py-3 text-sm" aria-live="polite">
      {error ? <p role="alert" className="text-red-600">{error}</p> : result !== null
        ? <pre className="m-0 whitespace-pre-wrap break-words">{JSON.stringify(result, null, 2)}</pre>
        : <p className="text-secondary">{busy ? "正在运行…" : "运行结果将显示在这里。"}</p>}
    </div>
  </section>;
}

function InlineQuestion({item, renderMarkdown, save, target, version, onSelfCheck}: {
  item: LessonReading["exercises"][number]; renderMarkdown: (text: string) => ReactNode;
  save?: SaveAnswer; target?: ReaderTarget; version?: string; onSelfCheck: () => void;
}) {
  const name = useId();
  const [selected, setSelected] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [notes, setNotes] = useState("");
  const {markHelp, usedHelp} = usePracticeHelp(target?.slug ?? "", target?.node ?? "", target?.workspace, version, item.id);
  const [sending, setSending] = useState(false);
  const [retry, setRetry] = useState<{value: string; operation: string; assisted: boolean}>();
  const {opts, ans} = item;
  const choice = !!opts?.length && Number.isInteger(ans) && ans! >= 0 && ans! < opts.length;
  const expected = typeof item.expected_output === "string" && item.expected_output.trim() ? item.expected_output : "";
  const references = [item.answer, item.criteria, item.预测, item.比对, item.交付物, item.证据, item.why]
    .filter((value): value is string => typeof value === "string" && !!value.trim());
  async function confirm() {
    if (sending) return;
    setConfirmed(true);
    if (!choice && !expected) return onSelfCheck();
    if (!save) return;
    const value = choice ? selected : notes;
    const attempt = retry?.value === value ? retry : {value, operation: crypto.randomUUID(), assisted: usedHelp()};
    setSending(true);
    try {
      await save(item.id, value, attempt.assisted, attempt.operation);
      setRetry(undefined);
    } catch {
      setRetry(attempt);
      markHelp();
    } finally {
      setSending(false);
    }
  }
  return <fieldset disabled={sending} className="lesson-question min-w-0 space-y-3 rounded-xl border bg-[var(--surface-subtle)] px-4 pb-4">
    <legend className="px-2 text-xs font-semibold text-[var(--link)]">随堂自测</legend>
    <div className="[&_p]:whitespace-pre-wrap">{renderMarkdown(questionMarkdown(item.q))}</div>
    {item.hint && <details onToggle={event => {if (event.currentTarget.open) markHelp();}}>
      <summary className="cursor-pointer text-sm text-[var(--link)]">查看提示</summary>
      {renderMarkdown(item.hint)}
    </details>}
    {choice && opts ? <>
      {opts.length > 4 ? <select aria-label="选择答案" value={selected}
        className="w-full rounded-lg border bg-[var(--surface-subtle)] p-2 text-sm"
        onChange={event => {setSelected(event.target.value); setConfirmed(false);}}>
        <option value="">请选择</option>
        {opts.map((opt, index) => <option key={index} value={index}>{opt}</option>)}
      </select> : opts.map((opt, index) => <label key={index} className={`lesson-option ${selected === String(index) ? "lesson-option-selected" : ""}`}>
        <input className="mt-1 accent-brand" type="radio" name={name} checked={selected === String(index)}
          onChange={() => {setSelected(String(index)); setConfirmed(false);}}/>
        <span className="min-w-0 whitespace-pre-wrap break-words">{opt}</span>
      </label>)}
      <Action tone={selected === "" ? "subtle" : "primary"} className="min-h-9 px-3 py-1.5" disabled={selected === "" || (confirmed && !!save && !retry)} onClick={() => void confirm()}>确认选项</Action>
      {confirmed && <div role="status" className="rounded-lg bg-[var(--surface-subtle)] p-3 text-sm">
        <p className="font-medium">{Number(selected) === ans ? "回答正确" : `回答错误。正确答案是 ${opts[ans!]}`}</p>
        {item.why && renderMarkdown(item.why)}
      </div>}
    </> : <>
      {expected && <p className="text-sm text-secondary">在本机编写并运行代码，只粘贴输出。保留空格和大小写。</p>}
      <textarea aria-label={expected ? "运行结果" : "记录自己的想法"} value={notes} maxLength={20000} rows={3}
        className="w-full rounded-lg border bg-[var(--surface-subtle)] p-2 text-sm"
        onChange={event => {setNotes(event.target.value); setConfirmed(false);}}/>
      <Action disabled={!notes.trim() || (confirmed && !!save && !retry)} onClick={() => void confirm()}>提交答案</Action>
      {confirmed && <div role="status" className="space-y-2 text-sm">
        {expected ? <>
          <p className="font-medium">{output(notes) === output(expected) ? "运行结果正确" : "输出不一致，请对照预期结果"}</p>
          {output(notes) !== output(expected) && <pre className="overflow-auto">{expected}</pre>}
          {item.why && renderMarkdown(item.why)}
        </> : <>
          <p className="font-medium">{references.length ? "请对照参考答案与要点自查" : "本题没有参考答案，请结合课文自查。"}</p>
          {references.map((line, i) => <div key={i}>{renderMarkdown(line)}</div>)}
        </>}
      </div>}
      {typeof item.sample_code === "string" && item.sample_code && <details onToggle={event => {if (event.currentTarget.open) markHelp();}}>
        <summary className="cursor-pointer text-sm text-[var(--link)]">查看示例代码</summary>
        <pre className="overflow-auto"><code>{item.sample_code}</code></pre>
      </details>}
    </>}
    {retry && confirmed && <p role="alert" className="text-sm">已在本页核对，学习记录未同步。
      <button type="button" className="text-[var(--link)]" onClick={() => void confirm()}>重试保存</button></p>}
  </fieldset>;
}

export function LessonReader({reading, fileUrl, checkpoint, checkpointHref, target}: {
  reading: LessonReading; fileUrl: string; checkpoint?: string | null; checkpointHref: string;
  target?: ReaderTarget;
}) {
  const sections = useMemo(() => lessonSections(reading.markdown), [reading.markdown]);
  const links = useMemo(() => sectionLinks(sections.map(section => section.title)), [sections]);
  const terms = useMemo(() => reading.terms ?? [], [reading.terms]);
  const glossary = useMemo(() => glossaryLinks(terms), [terms]);
  const dialog = useRef<HTMLDialogElement>(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [preview, setPreview] = useState<{url: string; text?: string; error?: boolean}>();
  const [signal, setSignal] = useState(reading.signal);
  const [selfCheck, setSelfCheck] = useState("");
  const group = reading.exercises.filter(item => item.tier);
  const layered = group.length === 3 && group.every((q, i) =>
    q.anchor === group[0].anchor && q.tier === ["快速自测", "独立实操", "进阶挑战"][i]);
  const pending = group.find(item => signal?.weak.includes(item.id)) ??
    group.find(item => !signal?.attempts[item.id] && item.id !== selfCheck);
  const suggested = pending ?? group[2];
  const [active, setActive] = useState(suggested?.id ?? "");
  const advice = !pending ? (selfCheck ? "三层练习已尝试，实操请对照标准自查。" : "三层练习都已答对，试着换一组输入再练一次。")
    : signal?.mode === "review" ? "还有错题，回看讲解后再试一次。"
    : signal?.mode === "challenge" ? "已有两题首次独立答对，可以挑战新条件。"
    : signal?.mode === "apply" ? "换一组输入，试着独立完成。"
    : "熟悉这部分？可以直接练习。";
  const version = reading.practice_version;
  const save: SaveAnswer | undefined = version && target ? async (question, value, assisted, operation) => {
    const response = await api.submitInline(target.slug, target.node,
      {question, version, expected_revision: 0, value, assisted, operation}, target.workspace);
    const count = (s?: LessonSignal) => Object.values(s?.attempts ?? {}).reduce((sum, item) => sum + item.tries, 0);
    setSignal(current => count(response.signal) >= count(current) ? response.signal : current);
  } : undefined;

  useEffect(() => {
    if (!previewUrl) return;
    const controller = new AbortController();
    fetch(previewUrl, {signal: controller.signal}).then(response => {
      if (!response.ok) throw new Error();
      return response.text();
    }).then(text => {
      if (!controller.signal.aborted) setPreview({url: previewUrl, text});
    }).catch(() => {
      if (!controller.signal.aborted) setPreview({url: previewUrl, error: true});
    });
    return () => controller.abort();
  }, [previewUrl]);

  function urlTransform(value: string, key: string, sourceUrl = fileUrl) {
    const safe = defaultUrlTransform(value);
    if (safe.startsWith("#") && sourceUrl === fileUrl) return links.resolve(safe);
    if (!safe || safe.startsWith("#")) return safe;
    if (safe.includes("\\") || safe.startsWith("/") || safe.startsWith("?")) return "";
    if (/^https?:\/\//i.test(safe)) return key === "src" ? "" : URL.parse(safe)?.href ?? "";
    if (/^[\w+.-]+:/.test(safe)) return "";
    const location = new URL(sourceUrl, "http://lesson.local");
    const result = URL.parse(safe, location);
    const scope = location.pathname.split("/files/")[0];
    if (!result || result.origin !== location.origin || !result.pathname.startsWith(`${scope}/files/`)) return "";
    return result.pathname + result.search + result.hash;
  }

  function markdown(text: string, sourceUrl = fileUrl) {
    return <Markdown content={text} remarkPlugins={sourceUrl === fileUrl ? [links.plugin, glossary] : []}
      urlTransform={(value, key) => urlTransform(value, key, sourceUrl)} components={{
      a: ({href, title, children}) => href?.startsWith("#term:") ? <GlossaryTerm
        entry={terms.find(entry => entry.term === decodeURIComponent(href.slice("#term:".length))) ?? {
          term: title ?? String(children), aliases: [], short_definition: title ?? "", status: "",
        }}>{children}</GlossaryTerm> : href ? <a href={href} onClick={event => {
        if (href.startsWith("#") && sourceUrl === fileUrl) {
          event.preventDefault();
          jumpTo(href);
        } else if (/^https?:\/\//i.test(href)) {
          event.preventDefault();
          openCourseSource(new URL(href));
        } else if (href.startsWith("/") && /\.md(?:[?#]|$)/i.test(href)) {
          event.preventDefault();
          setPreviewUrl(href);
          if (!dialog.current?.open) dialog.current?.showModal();
        }
      }}>{children}</a> : <span>{children}</span>,
    }}/>;
  }

  return <article aria-label="课件正文" className="lesson-document">
    {reading.task && <p className="mb-3 text-sm leading-6"><strong>学习任务</strong> · {reading.task}</p>}
    {!!(reading.concepts?.length || reading.prerequisites?.length) && <details className="mb-3 text-sm leading-6">
      <summary className="cursor-pointer text-[var(--link)]">本课能力与前置课时</summary>
      {!!reading.concepts?.length && <p><strong>本课能力</strong> · {reading.concepts.join("、")}</p>}
      {!!reading.prerequisites?.length && <p><strong>前置课时</strong> · {reading.prerequisites.join("、")}</p>}
    </details>}
    {sections.length > 1 && <details className="lesson-contents">
      <summary>本课目录</summary>
      <nav aria-label="本课目录">
        {sections.map((section, index) => section.title && <a key={index} href={`#lesson-section-${index}`}
          onClick={event => {
            event.preventDefault();
            jumpTo(`#lesson-section-${index}`);
          }}>{section.title}</a>)}
      </nav>
    </details>}
    {layered && <div className="mb-4 flex flex-wrap items-center gap-2 text-sm">
      <span className="text-secondary">{advice}</span>
      <button type="button" className="font-medium text-[var(--link)]" onClick={() => {
        setActive(suggested.id);
        jumpTo("#lesson-exercises");
      }}>{!pending ? "回顾练习" : signal?.mode === "review" ? "重练错题" : `直达${suggested.tier}`} ↓</button>
    </div>}
    {sections.map((section, index) => {
      if (!section.title && !section.blocks.length) return null;
      return <section id={`lesson-section-${index}`} data-section={String(index)} key={index} tabIndex={-1} className="lesson-section">
      {section.title && <div className="lesson-section-title">{markdown(`## ${section.title}`)}</div>}
      {section.blocks.map((block, n) => {
        if (block.kind === "markdown") return <div key={n}>{markdown(block.text)}</div>;
        if (block.name === "environment") {
          const item = reading.environments?.find(environment => environment.id === block.label);
          return item ? <EnvironmentCards key={n} items={[item]} target={target}/> : null;
        }
        if (block.name === "plugin") {
          const tool = reading.embedded_tools?.find(embed => embed.id === block.label);
          return tool ? <EmbeddedRunner key={n} tool={tool} target={target}
            initialCode={reading.exercises.find(item => item.sample_code)?.sample_code}/> : null;
        }
        if (block.name === "quiz") {
          const anchor = /锚点[：:]\s*(.+)$/.exec(block.label)?.[1].trim();
          if (!anchor) return null;
          if (anchor === checkpoint) return <p key={n} data-practice-anchor={anchor}>
            <Link href={checkpointHref} className="lesson-assessment"><ClipboardList size={18} aria-hidden="true"/>开始验收<ArrowUpRight size={15} aria-hidden="true"/></Link>
          </p>;
          const questions = reading.exercises.filter(item => item.anchor === anchor && item.q);
          const tiers = layered && questions.length === 3 && anchor === group[0].anchor;
          const selected = active || group[0]?.id;
          let explanation = index;
          while (explanation > 0 && !sections[explanation].blocks.slice(0, explanation === index ? n : undefined)
            .some(b => b.kind === "markdown" || b.name === "code")) explanation--;
          if (!sections[explanation].blocks.length) explanation = index;
          return questions.length ? <div key={n} data-practice-anchor={anchor} className="grid min-w-0 gap-3"
            id={tiers ? "lesson-exercises" : undefined} tabIndex={tiers ? -1 : undefined}>
            {tiers && <div className="flex flex-wrap gap-2" role="group" aria-label="练习层次">
              {questions.map(item => {
                const attempt = signal?.attempts[item.id];
                return <button key={item.id} type="button" aria-pressed={selected === item.id} onClick={() => setActive(item.id)}
                  className="rounded-lg border px-3 py-2 text-sm aria-pressed:border-brand aria-pressed:bg-brand/10 aria-pressed:text-[var(--link)]">
                  {item.tier}{attempt && <span className="ml-1 text-xs">{attempt.correct ? "已答对" : "待订正"}</span>}
                </button>;
              })}
            </div>}
            {questions.map(item => <div key={item.id} hidden={tiers && selected !== item.id}>
              <InlineQuestion item={item} renderMarkdown={markdown} save={save} target={target} version={version}
                onSelfCheck={() => setSelfCheck(item.id)}/>
            </div>)}
            {tiers && <div className="flex flex-wrap items-center gap-3 text-sm">
              <span aria-live="polite" className="text-secondary">{advice}</span>
              {pending && selected !== suggested.id && <button type="button" className="text-[var(--link)]"
                onClick={() => setActive(suggested.id)}>去做{suggested.tier}</button>}
              <button type="button" className="ml-auto text-[var(--link)]" onClick={() => jumpTo(`#lesson-section-${explanation}`)}>回看讲解 ↑</button>
            </div>}
          </div> : null;
        }
        if (block.name === "flow") return <LessonFlow key={n} source={block.text}/>;
        if (block.name === "svg" || block.name === "figure") {
          const alt = /^alt:[ \t]*(.*)$/m.exec(block.text)?.[1] ?? "";
          const caption = /^caption:[ \t]*(.*)$/m.exec(block.text)?.[1];
          const svg = /<svg\b[\s\S]*?<\/svg>/i.exec(block.text)?.[0];
          const flow = flowSource(svg);
          if (flow) return <LessonFlow key={n} source={flow}/>;
          // The old figure's alt text joins steps with 顿号, which can also occur inside a step.
          const legacySteps = svg?.startsWith('<svg viewBox="0 0 360 ') && caption && alt.startsWith(`${caption}。依次是`)
            ? [...svg.matchAll(/<text x="180"[^>]*>([^<]*)<\/text>/g)].map(([, step]) => step.replaceAll("&amp;", "&").replaceAll("&quot;", '"').replaceAll("&#x27;", "'"))
            : null;
          if (legacySteps && legacySteps.length >= 2 && legacySteps.length <= 5 &&
              legacySteps.join("、") === alt.slice(`${caption}。依次是`.length) &&
              legacySteps.every(step => !step.includes("|") && !step.includes("->"))) {
            return <LessonFlow key={n} source={[caption, ...legacySteps].join("\n")}/>;
          }
          const src = block.name === "figure" ? urlTransform(block.label, "src") : svg &&
            `data:image/svg+xml;charset=utf-8,${encodeURIComponent(svg.replace(/^<svg\b(?![^>]*\bxmlns=)/i, '<svg xmlns="http://www.w3.org/2000/svg"'))}`;
          if (!src) return caption ? <p key={n}>{caption}</p> : null;
          return <figure className="lesson-figure text-center" key={n}>
            {/* The SVG is loaded in image mode, without an executable document. */}
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={src} alt={alt}
              className={`mx-auto max-h-96 max-w-full ${svg?.includes("currentColor") ? "lesson-diagram" : ""}`}/>
            {caption && <figcaption className="mt-2 text-sm">{caption}</figcaption>}
          </figure>;
        }
        if (block.name === "code") {
          const [metadata, ...code] = block.text.split(/\n\s*\n/);
          const hasMetadata = /^(?:caption|alt):/.test(metadata);
          const caption = hasMetadata ? /(?:^|\n)caption:\s*([\s\S]+?)(?=\nalt:|$)/.exec(metadata)?.[1].trim() : "";
          const body = hasMetadata ? code.join("\n\n") : block.text;
          return <figure key={n} className="lesson-figure">
            {block.label && <div className="mb-2 text-xs font-medium">{block.label}</div>}
            <pre className="overflow-auto whitespace-pre"><code>{body.trimEnd()}</code></pre>
            {caption && <figcaption className="mt-2 text-sm">{markdown(caption)}</figcaption>}
          </figure>;
        }
        const icon = block.name === "warn" ? TriangleAlert : block.name === "practice" ? CheckCircle2 : Lightbulb;
        const Icon = icon;
        const callout = ["tip", "warn", "note", "practice"].includes(block.name);
        return <aside key={n} className={callout ? "lesson-callout" : "lesson-resources"}>
          {block.label && <p className="mb-2 flex items-center gap-2 text-sm font-semibold">
            {callout && <Icon size={16} aria-hidden="true"/>}{block.label.split("|").at(-1)?.trim()}
          </p>}
          {markdown(block.text)}
        </aside>;
      })}
    </section>;
    })}
    <dialog aria-label="课程资料" ref={dialog} onClose={() => {setPreviewUrl(""); setPreview(undefined);}}
      className="m-auto max-h-[85vh] w-[min(44rem,90vw)] overflow-y-auto rounded-xl border bg-[var(--surface-card)] p-5 text-[var(--foreground)] backdrop:bg-black/40">
      <div className="mb-3 flex justify-end">
        <Action tone="subtle" onClick={() => dialog.current?.close()}>关闭资料</Action>
      </div>
      {preview?.url !== previewUrl ? <p role="status">正在读取资料…</p>
        : preview?.error ? <p role="alert">暂时无法读取资料。</p>
        : preview?.text ? markdown(preview.text, previewUrl) : null}
    </dialog>
  </article>;
}
