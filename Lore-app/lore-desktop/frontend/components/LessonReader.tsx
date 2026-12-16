"use client";

import { useEffect, useId, useMemo, useRef, useState, type ReactNode } from "react";
import { defaultUrlTransform } from "react-markdown";
import Link from "next/link";
import { ArrowUpRight, CheckCircle2, ClipboardList, Lightbulb, TriangleAlert } from "lucide-react";
import type { LessonReading } from "@/lib/types";
import { openCourseSource } from "@/lib/learning";
import { Action } from "./LearningUI";
import { LessonFlow } from "./LessonFlow";
import Markdown from "./Markdown";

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
    const directive = !fence && /^::: (quiz|practice|code|tip|warn|note|figure|svg|flow|resources|related)(?:\s+(.*))?$/.exec(line);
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

function InlineQuestion({item, renderMarkdown}: {
  item: LessonReading["exercises"][number]; renderMarkdown: (text: string) => ReactNode;
}) {
  const name = useId();
  const [selected, setSelected] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [notes, setNotes] = useState("");
  const {opts, ans} = item;
  const choice = !!opts?.length && Number.isInteger(ans) && ans! >= 0 && ans! < opts.length;
  return <fieldset className="lesson-question min-w-0 space-y-3 rounded-xl border bg-[var(--surface-subtle)] px-4 pb-4">
    <legend className="px-2 text-xs font-semibold text-[var(--link)]">随堂自测</legend>
    {renderMarkdown(item.q)}
    {choice && opts ? <>
      {opts.length > 4 ? <select aria-label="选择答案" value={selected}
        className="w-full rounded-lg border bg-[var(--surface-subtle)] p-2 text-sm"
        onChange={event => {setSelected(event.target.value); setConfirmed(false);}}>
        <option value="">请选择</option>
        {opts.map((opt, index) => <option key={index} value={index}>{opt}</option>)}
      </select> : opts.map((opt, index) => <label key={index} className={`lesson-option ${selected === String(index) ? "lesson-option-selected" : ""}`}>
        <input className="mt-1 accent-brand" type="radio" name={name} checked={selected === String(index)}
          onChange={() => {setSelected(String(index)); setConfirmed(false);}}/>
        <span className="min-w-0 break-words">{opt}</span>
      </label>)}
      <Action tone={selected === "" ? "subtle" : "primary"} className="min-h-9 px-3 py-1.5" disabled={selected === ""} onClick={() => setConfirmed(true)}>确认选项</Action>
      {confirmed && <div role="status" className="rounded-lg bg-[var(--surface-subtle)] p-3 text-sm">
        <p className="font-medium">{Number(selected) === ans ? "回答正确" : `回答错误。正确答案是 ${opts[ans!]}`}</p>
        {item.why && renderMarkdown(item.why)}
      </div>}
    </> : <>
      <textarea aria-label="记录自己的想法" value={notes} maxLength={20000} rows={3}
        className="w-full rounded-lg border bg-[var(--surface-subtle)] p-2 text-sm"
        onChange={event => setNotes(event.target.value)}/>
      {item.answer && <details><summary className="cursor-pointer text-sm">查看参考答案</summary>
        {renderMarkdown(item.answer)}{item.criteria && renderMarkdown(item.criteria)}
      </details>}
    </>}
  </fieldset>;
}

export function LessonReader({reading, fileUrl, checkpoint, checkpointHref}: {
  reading: LessonReading; fileUrl: string; checkpoint?: string | null; checkpointHref: string;
}) {
  const sections = useMemo(() => lessonSections(reading.markdown), [reading.markdown]);
  const dialog = useRef<HTMLDialogElement>(null);
  const [previewUrl, setPreviewUrl] = useState("");
  const [preview, setPreview] = useState<{url: string; text?: string; error?: boolean}>();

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
    return <Markdown content={text} urlTransform={(value, key) => urlTransform(value, key, sourceUrl)} components={{
      a: ({href, children}) => href ? <a href={href} onClick={event => {
        if (/^https?:\/\//i.test(href)) {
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
    {sections.length > 4 && <details className="lesson-contents">
      <summary>本课目录</summary>
      <nav aria-label="本课目录">
        {sections.map((section, index) => section.title && <a key={index} href={`#lesson-section-${index}`}
          onClick={event => {
            event.preventDefault();
            const section = document.getElementById(`lesson-section-${index}`);
            section?.scrollIntoView({block: "start"});
            section?.focus({preventScroll: true});
          }}>{section.title}</a>)}
      </nav>
    </details>}
    {sections.map((section, index) => {
      if (!section.title && !section.blocks.length) return null;
      return <section id={`lesson-section-${index}`} data-section={String(index)} key={index} tabIndex={-1} className="lesson-section">
      {section.title && <div className="lesson-section-title">{markdown(`## ${section.title}`)}</div>}
      {section.blocks.map((block, n) => {
        if (block.kind === "markdown") return <div key={n}>{markdown(block.text)}</div>;
        if (block.name === "quiz") {
          const anchor = /锚点[：:]\s*(.+)$/.exec(block.label)?.[1].trim();
          if (!anchor) return null;
          if (anchor === checkpoint) return <p key={n} data-practice-anchor={anchor}>
            <Link href={checkpointHref} className="lesson-assessment"><ClipboardList size={18} aria-hidden="true"/>打开验收答题卡<ArrowUpRight size={15} aria-hidden="true"/></Link>
          </p>;
          const questions = reading.exercises.filter(item => item.anchor === anchor && item.q);
          return questions.length ? <div key={n} data-practice-anchor={anchor} className="grid gap-3">
            {questions.map(item => <InlineQuestion key={item.id} item={item} renderMarkdown={markdown}/>)}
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
