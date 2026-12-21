"use client";

import Link from "next/link";
import {useEffect, useRef, useState} from "react";
import {ArrowLeft, BookOpen, Check, ClipboardList, List, Maximize2, Minimize2, PanelLeftClose, PanelLeftOpen, X} from "lucide-react";
import {courseURL, lessonURL, practiceURL, readingURL, type LessonTarget} from "@/lib/courseRoutes";
import type {GraphNode, PracticeResume} from "@/lib/types";
import {LessonView} from "./LessonView";
import {PracticeSheet} from "./PracticeSheet";

export function CourseOutline({nodes, target, reading = false, onNavigate, drawer = false}: {
  nodes: GraphNode[];
  target: LessonTarget;
  reading?: boolean;
  onNavigate?: () => void;
  drawer?: boolean;
}) {
  const list = useRef<HTMLOListElement>(null);
  useEffect(() => {
    list.current?.querySelector('[aria-current="step"]')?.scrollIntoView({block: "nearest"});
  }, [target.id]);
  return <ol ref={list} data-testid={drawer ? undefined : "course-outline"} className="space-y-1 p-2">
    {nodes.map(node => <li key={node.id}>
      <Link data-testid={drawer ? undefined : "outline-node-" + node.id}
        aria-current={node.id === target.id ? "step" : undefined}
        href={reading ? lessonURL({...target, id: node.id}) : courseURL(target.slug, target.workspace, node.id)}
        scroll={false} onClick={onNavigate} className="outline-entry">
        <span className="outline-index" data-completed={node.status === "已学完"}>
          {node.status === "已学完" ? <><Check size={15} aria-hidden="true"/><span className="sr-only">{node.index}</span></> : node.index}
        </span>
        <span className="min-w-0"><span className="block break-words text-sm font-medium">{node.title}</span>
          <span className="mt-0.5 block text-xs opacity-75">{node.kind} · {node.status}</span>
        </span>
      </Link>
    </li>)}
  </ol>;
}

export function StudyShell({target, nodes, total, section, anchor, resume, onProgress, outlineCollapsed, onToggleOutline}: {
  target: LessonTarget;
  nodes: GraphNode[];
  total: number;
  section: "reading" | "practice";
  anchor?: string;
  resume?: PracticeResume;
  onProgress: (node: GraphNode) => void;
  outlineCollapsed: boolean;
  onToggleOutline: () => void;
}) {
  const [focusRequested, setFocus] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const directory = useRef<HTMLDialogElement>(null);
  const directoryButton = useRef<HTMLButtonElement>(null);
  const practice = section === "practice";
  // Keep inline answers and scroll position, but never start a reading session on a direct practice link.
  const [readerId, setReaderId] = useState(practice ? null : target.id);
  const focus = focusRequested && !practice;
  const readingHref = readingURL(target, resume, anchor === "独立验收" ? anchor : undefined);
  const completed = nodes.filter(node => node.status === "已学完").length;
  const current = nodes.find(node => node.id === target.id);
  const assessment = current?.checkpoint_required && (!resume || anchor === "独立验收");
  const final = assessment && current.index === total;
  return <section className="study-shell" data-focus={focus} data-tool={practice ? "practice" : undefined}
    data-outline-collapsed={outlineCollapsed}
    aria-label={target.title} data-testid="course-node-detail">
    <header className="study-toolbar">
      <Link className="study-command" href={courseURL(target.slug, target.workspace, target.id, target.courseView)} title="返回课程">
        <ArrowLeft size={17} aria-hidden="true"/><span className="sr-only">返回课程</span>
      </Link>
      <button className="study-command study-directory-trigger" ref={directoryButton} type="button" aria-haspopup="dialog"
        onClick={() => {setDrawerOpen(true); directory.current?.showModal();}} title="课时目录"><List size={18} aria-hidden="true"/><span className="sr-only">课时目录</span></button>
      <button className="study-command study-directory-toggle" type="button" aria-controls="study-outline"
        aria-expanded={!outlineCollapsed} aria-label={outlineCollapsed ? "展开课时目录" : "收起课时目录"}
        title={outlineCollapsed ? "展开课时目录" : "收起课时目录"} onClick={onToggleOutline}>
        {outlineCollapsed ? <PanelLeftOpen size={18} aria-hidden="true"/> : <PanelLeftClose size={18} aria-hidden="true"/>}
      </button>
      <h1 title={target.title} aria-live="polite">{target.title}</h1>
      <span className="study-progress" aria-label={`已完成 ${completed} 节，共 ${total} 节`}>
        {total > 0 && <progress aria-hidden="true" value={completed} max={total} className="course-progress"/>}{completed}/{total}
      </span>
      {!focus && (assessment || practice || resume) && <nav aria-label="课时导航" className="study-tools">
        <Link className="study-command" href={readingHref} scroll={false} aria-current={practice ? undefined : "page"} title={practice ? "返回原文" : "课件"}>
          <BookOpen size={17} aria-hidden="true"/><span>{practice ? "返回原文" : "课件"}</span>
        </Link>
        <Link className="study-command"
          href={practiceURL(target, resume, assessment ? "独立验收" : undefined)} scroll={false} aria-current={practice ? "page" : undefined}>
          <ClipboardList size={17} aria-hidden="true"/><span>{final ? "结课考核" : assessment ? "节点验收" : "答题卡"}</span>
        </Link>
      </nav>}
      {!practice && <button className="study-command" type="button" aria-pressed={focus} onClick={() => setFocus(value => !value)}
        title={focus ? "退出专注" : "专注阅读"}>
        {focus ? <Minimize2 size={18} aria-hidden="true"/> : <Maximize2 size={18} aria-hidden="true"/>}
        <span className="sr-only">{focus ? "退出专注" : "专注阅读"}</span>
      </button>}
    </header>
    <div className="study-layout">
      {!practice && !focus && !outlineCollapsed && <nav id="study-outline" className="study-outline" aria-label="课时目录">
        <p className="outline-title">课时目录<span>{nodes.length} 节</span></p>
        <CourseOutline nodes={nodes} target={target} reading/>
      </nav>}
      {readerId === target.id && <section key={target.id} className="study-reader" hidden={practice} aria-label="课程原文">
        <LessonView embedded openAnchor={practice ? null : anchor}
          completed={current?.status === "已学完"} onProgress={onProgress}/>
      </section>}
      {practice && <section className="study-tool" aria-label="练习">
        <PracticeSheet embedded onProgress={onProgress}/>
      </section>}
    </div>
    <dialog ref={directory} className="study-directory" aria-labelledby="study-directory-title"
      onClose={() => {setDrawerOpen(false); directoryButton.current?.focus();}}>
      <div className="study-toolbar">
        <h2 id="study-directory-title" className="flex-1 font-semibold">课时目录</h2>
        <button className="study-command" type="button" onClick={() => directory.current?.close()} aria-label="关闭目录"><X size={18}/></button>
      </div>
      {drawerOpen && <CourseOutline nodes={nodes} target={target} reading drawer onNavigate={() => directory.current?.close()}/>}
    </dialog>
  </section>;
}
