"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { useTheme } from "@/lib/theme";
import clsx from "clsx";
import {
  BookOpen,
  House,
  ChevronDown,
  ChevronRight,
  GraduationCap,
  Loader2,
  MessagesSquare,
  Moon,
  NotebookPen,
  PanelLeftClose,
  PanelLeftOpen,
  Pencil,
  Plus,
  Settings,
  Sun,
  Trash2,
} from "lucide-react";
import { RuntimeFooter, useRuntime } from "./Runtime";
import { useWorkspace } from "@/lib/workspace";
import { useResizable } from "@/lib/useResizable";
import { api } from "@/lib/api";
import type { SessionMeta } from "@/lib/types";
import pkg from "../package.json";

const navItems = [
  { href: "/", label: "首页", icon: House, startsNewSession: false },
  // 「新对话」既是导航入口也是新会话动作：点它回到一个干净的新对话界面
  { href: "/chat", label: "新对话", icon: MessagesSquare, startsNewSession: true },
  { href: "/courses", label: "我的课程", icon: GraduationCap, startsNewSession: false },
  { href: "/misconceptions", label: "概念本", icon: NotebookPen, startsNewSession: false },
];

// 侧边栏宽度：默认 240px（原 w-60），可拖拽范围 180–420px，刷新后保留
const SIDEBAR_WIDTH_KEY = "studymate-sidebar-width";
const SIDEBAR_DEFAULT_WIDTH = 240;
const SIDEBAR_MIN_WIDTH = 180;
const SIDEBAR_MAX_WIDTH = 420;

// 折叠态：收成 60px 图标轨，刷新后保留
const SIDEBAR_COLLAPSED_KEY = "studymate-sidebar-collapsed";
const SIDEBAR_COLLAPSED_WIDTH = 60;

// 会话列表默认可见条数（2026-10-05 拍板①取 5）：更多历史收进「展开历史会话」，
// 防止会话条目过多把下方的科目区挤出可视范围
const SESSION_VISIBLE_COUNT = 5;


/** 按工作区分组后的一组会话（key = 规整路径，path = 原始路径，name = 组名/basename） */
interface ProjectGroup {
  key: string;
  path: string;
  name: string;
  sessions: SessionMeta[];
}

/** 分组键：Windows 大小写不敏感，统一转小写 + 反斜杠归正斜杠；不同父目录同名不合并 */
function normalizeWorkspaceKey(path: string): string {
  return path.replace(/\\/g, "/").replace(/\/+$/, "").toLowerCase();
}

/** 组名取路径 basename（原始大小写）；尾部分隔符先去掉，兼容 D:\proj\ 与 /proj/ */
function workspaceName(path: string): string {
  const trimmed = path.replace(/[\\/]+$/, "");
  const at = Math.max(trimmed.lastIndexOf("/"), trimmed.lastIndexOf("\\"));
  return at >= 0 ? trimmed.slice(at + 1) : trimmed;
}

export function Sidebar() {
  const pathname = usePathname();
  const { shared } = useRuntime();
  const router = useRouter();
  const {
    sessions,
    subjects,
    activeSessionId,
    runningSessionId,
    setActiveSessionId,
    setActiveNodeId,
    refreshSessions,
    newSession,
    openSession,
    deleteSession,
    renameSession,
  } = useWorkspace();

  // 拖拽调宽逻辑与右侧栏（RightRail）共用一套 useResizable
  const { width, resizing, startResize } = useResizable({
    storageKey: SIDEBAR_WIDTH_KEY,
    defaultWidth: SIDEBAR_DEFAULT_WIDTH,
    minWidth: SIDEBAR_MIN_WIDTH,
    maxWidth: SIDEBAR_MAX_WIDTH,
    side: "left",
  });

  const {theme, applyMode} = useTheme();
  const [collapsePreference, setCollapsed] = useState(false);
  const [compactWindow, setCompactWindow] = useState(false);
  const [compactOpen, setCompactOpen] = useState(false);
  const sidebar = useRef<HTMLElement>(null);
  const toggleButton = useRef<HTMLButtonElement>(null);
  const collapsed = compactWindow ? !compactOpen : collapsePreference;
  // 区块折叠与会话历史展开都是界面态：不持久化，每次进来回到「收起历史」的默认形态
  const [sessionsOpen, setSessionsOpen] = useState(true);
  const [historyExpanded, setHistoryExpanded] = useState(false);
  // 「项目」折叠区：区块折叠 + 各组历史展开（组默认展开、折叠态不持久化）
  const [projectsOpen, setProjectsOpen] = useState(true);
  const [collapsedGroups, setCollapsedGroups] = useState<Set<string>>(new Set());
  const [groupHistoryExpanded, setGroupHistoryExpanded] = useState<Set<string>>(new Set());

  // 折叠态：首帧保持展开（避免 SSR 不一致），水合后恢复持久化值
  useEffect(() => {
    try {
      setCollapsed(localStorage.getItem(SIDEBAR_COLLAPSED_KEY) === "1");
    } catch {
      // localStorage 不可用时保持展开
    }
  }, [shared]);

  useEffect(() => {
    if (!shared) return;
    const query = window.matchMedia?.("(max-width: 759px)");
    if (!query) return;
    const update = () => {
      setCompactWindow(query.matches);
      setCompactOpen(false);
    };
    update();
    query.addEventListener?.("change", update);
    return () => query.removeEventListener?.("change", update);
  }, [shared]);

  useEffect(() => {
    if (!compactOpen) return;
    const dismiss = (event: PointerEvent) => {
      if (event.target instanceof Node && !sidebar.current?.contains(event.target)) setCompactOpen(false);
    };
    document.addEventListener("pointerdown", dismiss);
    return () => document.removeEventListener("pointerdown", dismiss);
  }, [compactOpen]);

  const toggleCollapsed = () => {
    requestAnimationFrame(() => toggleButton.current?.focus());
    if (compactWindow) {
      setCompactOpen(!compactOpen);
      return;
    }
    setCollapsed((prev) => {
      const next = !prev;
      try {
        localStorage.setItem(SIDEBAR_COLLAPSED_KEY, next ? "1" : "0");
      } catch {
        // localStorage 不可用时仅本次会话生效
      }
      return next;
    });
  };

  const toggleTheme = () => applyMode(theme === "dark" ? "light" : "dark");

  const subjectName = (subjectSlug: string) => {
    const found = subjects.find((s) => s.slug === subjectSlug);
    return found ? found.name : subjectSlug;
  };

  // 科目选中态只在课程页出现（其他页面不表达"在看哪门科目"）

  // 分组：顶层「会话」只承接未绑定工作区的会话；绑定过的按规整路径归入「项目」各组。
  // 分组键用规整路径（大小写不敏感 + 分隔符归一），故不同父目录下同名文件夹不会合并；
  // 组名取原始路径 basename，组头 hover（title）显示完整原始路径。
  const { unboundSessions, projectGroups } = useMemo(() => {
    const unbound: SessionMeta[] = [];
    const groups = new Map<string, ProjectGroup>();
    for (const s of sessions) {
      const ws = s.workspace?.trim();
      if (!ws) {
        unbound.push(s);
        continue;
      }
      const key = normalizeWorkspaceKey(ws);
      const existing = groups.get(key);
      if (existing) existing.sessions.push(s);
      else groups.set(key, { key, path: ws, name: workspaceName(ws), sessions: [s] });
    }
    return { unboundSessions: unbound, projectGroups: Array.from(groups.values()) };
  }, [sessions]);

  // 会话可见列表：收起时只显示最近 N 条；活动会话即使排在 N 条之外也强制保留
  // （选中态不藏，否则「正在看的会话」会消失在展开按钮后面）。顶层与各项目组共用此口径。
  const capVisible = (list: SessionMeta[], expanded: boolean): SessionMeta[] => {
    if (expanded) return list;
    const top = list.slice(0, SESSION_VISIBLE_COUNT);
    const active = activeSessionId ? list.find((s) => s.id === activeSessionId) : null;
    if (active && !top.some((s) => s.id === active.id)) top.push(active);
    return top;
  };

  const visibleSessions = capVisible(unboundSessions, historyExpanded);
  const hiddenSessionCount = historyExpanded ? 0 : unboundSessions.length - visibleSessions.length;

  const toggleGroup = (key: string) => {
    setCollapsedGroups((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  const toggleGroupHistory = (key: string) => {
    setGroupHistoryExpanded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) next.delete(key);
      else next.add(key);
      return next;
    });
  };

  // 项目组头「+ 新会话」：把新会话直接绑定到该项目工作区
  const handleNewProjectSession = (workspace: string) => {
    newSession(workspace);
    router.push("/chat");
  };

  const handleOpenSession = (id: string) => {
    setCompactOpen(false);
    void openSession(id).catch(() => undefined);
    router.push("/chat");
  };

  const handleRename = async (id: string, current: string) => {
    const title = window.prompt("重命名会话", current);
    if (title === null) return;
    const trimmed = title.trim();
    if (!trimmed || trimmed === current) return;
    try {
      await renameSession(id, trimmed);
    } catch {
      // 失败时静默保留原列表
    }
  };

  const handleDelete = async (id: string, title: string) => {
    if (!window.confirm(`删除会话「${title}」？`)) return;
    try {
      await deleteSession(id);
    } catch {
      // 忽略删除失败
    }
  };

  // 删除整个项目：批量删该工作区下的会话（含附件），科目与文件夹保留。
  // 被删组里含当前活动会话时一并清掉活动态（与 deleteSession 同一做法）。
  const handleDeleteProject = async (group: ProjectGroup) => {
    const confirmed = window.confirm(
      `删除项目「${group.name}」？\n将删除其中 ${group.sessions.length} 条会话（含附件，不可恢复）；科目与文件夹保留。`,
    );
    if (!confirmed) return;
    try {
      await api.bulkDeleteSessions(group.path);
      if (activeSessionId && group.sessions.some((s) => s.id === activeSessionId)) {
        setActiveSessionId(null);
        setActiveNodeId(null);
      }
      await refreshSessions();
    } catch {
      // 删除失败时静默保留原列表
    }
  };

  // 顶层默认组与项目组共用同一份会话行 UI（重命名/删除/运行中转圈/科目徽标）
  const renderSessionRow = (s: SessionMeta) => (
    <div
      key={s.id}
      className={clsx(
        "group flex cursor-pointer items-center gap-1.5 rounded-lg px-2 py-1.5 text-sm transition-colors",
        activeSessionId === s.id
          ? "bg-brand/10 font-medium text-brand-dark dark:text-[var(--link)]"
          : "text-secondary hover:bg-[var(--muted)] hover:text-[var(--foreground)]",
      )}
    >
      {/* 正在产出回复 / 跑编排的会话：条目左侧转圈（2026-10-05 补充拍板） */}
      {runningSessionId === s.id && (
        <Loader2
          data-testid="session-running"
          className="h-3 w-3 shrink-0 animate-spin text-brand"
          aria-label="会话运行中"
        />
      )}
      <button type="button" onClick={() => handleOpenSession(s.id)}
        aria-current={activeSessionId === s.id ? "page" : undefined}
        className="min-w-0 flex-1 truncate rounded text-left">{s.title || "未命名会话"}</button>

      {s.subject_slug && (
        <span
          className="shrink-0 truncate rounded px-1.5 py-0.5 text-[10px] bg-[var(--surface-card)] text-muted border border-[var(--border)]"
          style={{ maxWidth: "4.5rem" }}
          title={subjectName(s.subject_slug)}
        >
          {subjectName(s.subject_slug)}
        </span>
      )}

      <span className="hidden shrink-0 items-center gap-0.5 group-hover:flex group-focus-within:flex">
        <button
          onClick={(e) => {
            e.stopPropagation();
            void handleRename(s.id, s.title);
          }}
          className="rounded p-1 opacity-60 transition-opacity hover:opacity-100"
          title="重命名"
        >
          <Pencil className="h-3 w-3" />
        </button>
        <button
          onClick={(e) => {
            e.stopPropagation();
            void handleDelete(s.id, s.title);
          }}
          className="rounded p-1 opacity-60 transition-opacity hover:opacity-100 hover:text-danger"
          title="删除"
        >
          <Trash2 className="h-3 w-3" />
        </button>
      </span>
    </div>
  );

  return (
    <aside
      ref={sidebar}
      className="app-sidebar relative flex shrink-0 flex-col border-r bg-[var(--surface-subtle)] select-none"
      data-compact-open={compactOpen}
      onKeyDown={event => {
        if (compactOpen && event.key === "Escape") toggleCollapsed();
      }}
      onBlur={event => {
        if (compactOpen && event.relatedTarget && !event.currentTarget.contains(event.relatedTarget)) setCompactOpen(false);
      }}
      style={{ borderColor: "var(--border)", width: collapsed ? SIDEBAR_COLLAPSED_WIDTH : width }}
    >
      {/* 拖拽调宽手柄：折叠态隐藏，展开态沿右边缘左右拖动（180–420px 并持久化） */}
      {!collapsed && !compactWindow && (
        <div
          role="separator"
          aria-orientation="vertical"
          aria-label="调整侧边栏宽度"
          title="拖动调整宽度"
          onMouseDown={startResize}
          className={clsx(
            "absolute inset-y-0 right-0 z-10 w-1.5 cursor-col-resize transition-colors",
            resizing ? "bg-brand/30" : "bg-transparent hover:bg-brand/20",
          )}
        />
      )}

      {/* 品牌 + 折叠按钮 */}
      {collapsed ? (
        <div className="flex items-center justify-center py-3.5">
          <button
            ref={toggleButton}
            aria-expanded={false}
            onClick={toggleCollapsed}
            title="展开侧边栏"
            aria-label="展开侧边栏"
            className="flex h-8 w-8 items-center justify-center rounded-lg transition-colors hover:bg-[var(--muted)]"
          >
            <PanelLeftOpen className="h-4 w-4" />
          </button>
        </div>
      ) : (
        <div className="flex items-center gap-2.5 py-4 pl-4 pr-3">
          {/* logo：public/icon-192.png（docs/images/logo.png 的 192×192 裁切版），圆角裁切 */}
          {shared ? <BookOpen className="h-6 w-6 text-[var(--link)]" /> : <img
            src="/icon-192.png"
            alt="Lore"
            width={28}
            height={28}
            className="h-7 w-7 shrink-0 rounded-xl object-cover shadow-xs"
          />}
          <span className="min-w-0 flex-1 truncate font-serif text-[17px] font-semibold tracking-tight text-[var(--foreground)]">
            Lore
          </span>
          <button
            ref={toggleButton}
            aria-expanded
            onClick={toggleCollapsed}
            title="折叠侧边栏"
            aria-label="折叠侧边栏"
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-lg transition-colors hover:bg-[var(--muted)]"
          >
            <PanelLeftClose className="h-4 w-4" />
          </button>
        </div>
      )}

      {/* 导航 */}
      <nav aria-label="主导航" className={clsx("flex flex-col gap-1 py-1.5", collapsed ? "px-2" : "px-3")}>
        {navItems.filter(item => shared || item.href !== "/").map((item) => {
          // 「新对话」只在真的没有活动会话时才算选中；否则选中交给会话行，
          // 避免「正在看历史会话」时导航和会话行同时发亮
          const active =
            (item.href === "/" ? pathname === "/" : pathname.startsWith(item.href)) &&
            (!item.startsNewSession || activeSessionId === null);
          const Icon = item.icon;
          return (
            <Link
              key={item.href}
              href={item.href}
              aria-current={active ? "page" : undefined}
              onClick={() => {
                setCompactOpen(false);
                if (item.startsNewSession) newSession();
              }}
              title={collapsed ? item.label : undefined}
              className={clsx(
                "flex items-center gap-3 rounded-xl py-2.5 text-sm font-medium transition-colors",
                collapsed ? "justify-center px-0" : "px-3",
                active
                  ? "bg-brand/10 text-brand-dark dark:text-[var(--link)]"
                  : "hover:bg-[var(--muted)]",
              )}
            >
              <Icon className="h-4 w-4 shrink-0" />
              {!collapsed && item.label}
            </Link>
          );
        })}
      </nav>

      <div className={clsx("flex-1 overflow-y-auto px-3 pb-2", collapsed && "hidden")}>
        {/* 会话 */}
        <div className="mt-3">
          <div className="mb-1.5 flex items-center justify-between px-2">
            <button
              onClick={() => setSessionsOpen((v) => !v)}
              aria-expanded={sessionsOpen}
              className="flex min-w-0 items-center gap-0.5 rounded-md py-0.5 text-[11px] font-medium tracking-wide uppercase text-muted transition-colors hover:text-secondary"
              title={sessionsOpen ? "收起会话列表" : "展开会话列表"}
            >
              {sessionsOpen ? (
                <ChevronDown className="h-3.5 w-3.5 shrink-0" />
              ) : (
                <ChevronRight className="h-3.5 w-3.5 shrink-0" />
              )}
              最近会话
            </button>
          </div>

          {sessionsOpen && (
            <>
              <div className="flex flex-col gap-0.5">
                {unboundSessions.length === 0 && (
                  <p className="px-2 py-2 text-xs text-muted">暂无会话</p>
                )}
                {visibleSessions.map(renderSessionRow)}
              </div>

              {/* 历史会话：默认隐藏第 N 条之后的条目，展开按钮查看全部（防止挤压科目区） */}
              {hiddenSessionCount > 0 && (
                <button
                  data-testid="session-history-expand"
                  onClick={() => setHistoryExpanded(true)}
                  className="mt-1 flex w-full items-center gap-1 rounded-lg px-2 py-1 text-left text-xs text-muted transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                >
                  <ChevronRight className="h-3 w-3 shrink-0" />
                  展开历史会话（还有 {hiddenSessionCount} 条）
                </button>
              )}
              {historyExpanded && unboundSessions.length > SESSION_VISIBLE_COUNT && (
                <button
                  data-testid="session-history-collapse"
                  onClick={() => setHistoryExpanded(false)}
                  className="mt-1 flex w-full items-center gap-1 rounded-lg px-2 py-1 text-left text-xs text-muted transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                >
                  <ChevronDown className="h-3 w-3 shrink-0" />
                  收起历史会话
                </button>
              )}
            </>
          )}
        </div>

        {/* 项目：按会话绑定的工作区路径分组；每组名 = basename，组头带删除 / + 新会话 */}
        {projectGroups.length > 0 && (
          <div data-testid="projects-section" className="mt-5">
            <div className="mb-1.5 flex items-center px-2">
              <button
                onClick={() => setProjectsOpen((v) => !v)}
                aria-expanded={projectsOpen}
                className="flex min-w-0 items-center gap-0.5 rounded-md py-0.5 text-[11px] font-medium tracking-wide uppercase text-muted transition-colors hover:text-secondary"
                title={projectsOpen ? "收起项目列表" : "展开项目列表"}
              >
                {projectsOpen ? (
                  <ChevronDown className="h-3.5 w-3.5 shrink-0" />
                ) : (
                  <ChevronRight className="h-3.5 w-3.5 shrink-0" />
                )}
                项目
              </button>
            </div>

            {projectsOpen && (
              <div className="flex flex-col gap-1.5">
                {projectGroups.map((group) => {
                  const groupOpen = !collapsedGroups.has(group.key);
                  const historyOpen = groupHistoryExpanded.has(group.key);
                  const rows = capVisible(group.sessions, historyOpen);
                  const hiddenCount = historyOpen
                    ? 0
                    : group.sessions.length - rows.length;
                  return (
                    <div
                      key={group.key}
                      data-testid="project-group"
                      data-workspace={group.path}
                      className="rounded-xl border border-[var(--border)] px-1 py-1"
                    >
                      <div className="flex items-center gap-0.5 px-1">
                        <button
                          onClick={() => toggleGroup(group.key)}
                          aria-expanded={groupOpen}
                          title={group.path}
                          className="flex min-w-0 flex-1 items-center gap-0.5 rounded-md py-0.5 text-left text-xs font-medium text-secondary transition-colors hover:text-[var(--foreground)]"
                        >
                          {groupOpen ? (
                            <ChevronDown className="h-3.5 w-3.5 shrink-0" />
                          ) : (
                            <ChevronRight className="h-3.5 w-3.5 shrink-0" />
                          )}
                          <span className="min-w-0 flex-1 truncate">{group.name}</span>
                        </button>
                        <button
                          data-testid="project-delete"
                          onClick={() => void handleDeleteProject(group)}
                          className="shrink-0 rounded p-1 text-muted transition-colors hover:bg-[var(--muted)] hover:text-danger"
                          title={`删除项目「${group.name}」`}
                        >
                          <Trash2 className="h-3.5 w-3.5" />
                        </button>
                        <button
                          data-testid="project-new-session"
                          onClick={() => handleNewProjectSession(group.path)}
                          className="flex shrink-0 items-center gap-0.5 rounded-md px-1.5 py-0.5 text-xs text-muted transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                          title={`在「${group.name}」新建会话`}
                        >
                          <Plus className="h-3.5 w-3.5" />
                          新会话
                        </button>
                      </div>

                      {groupOpen && (
                        <div className="mt-0.5">
                          <div className="flex flex-col gap-0.5">
                            {rows.map(renderSessionRow)}
                          </div>
                          {hiddenCount > 0 && (
                            <button
                              data-testid="project-history-expand"
                              onClick={() => toggleGroupHistory(group.key)}
                              className="mt-1 flex w-full items-center gap-1 rounded-lg px-2 py-1 text-left text-xs text-muted transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                            >
                              <ChevronRight className="h-3 w-3 shrink-0" />
                              展开历史会话（还有 {hiddenCount} 条）
                            </button>
                          )}
                          {historyOpen && group.sessions.length > SESSION_VISIBLE_COUNT && (
                            <button
                              data-testid="project-history-collapse"
                              onClick={() => toggleGroupHistory(group.key)}
                              className="mt-1 flex w-full items-center gap-1 rounded-lg px-2 py-1 text-left text-xs text-muted transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
                            >
                              <ChevronDown className="h-3 w-3 shrink-0" />
                              收起历史会话
                            </button>
                          )}
                        </div>
                      )}
                    </div>
                  );
                })}
              </div>
            )}
          </div>
        )}

      </div>

      {/* 底栏：主题切换 + 设置 */}
      <div
        className={clsx("border-t py-2.5", collapsed ? "px-2" : "px-3")}
        style={{ borderColor: "var(--border)" }}
      >
        <div className={clsx("flex items-center gap-1.5", collapsed && "flex-col gap-2")}>
          <Link
            href="/settings/providers"
            aria-current={pathname.startsWith("/settings") ? "page" : undefined}
            onClick={() => setCompactOpen(false)}
            title={collapsed ? "设置" : undefined}
            className={clsx(
              "flex items-center gap-2.5 rounded-xl py-2 text-sm font-medium transition-colors",
              collapsed ? "w-8 justify-center px-0" : "flex-1 px-3",
              pathname.startsWith("/settings")
                ? "bg-brand/10 text-brand-dark dark:text-[var(--link)]"
                : "hover:bg-[var(--muted)]",
            )}
          >
            <Settings className="h-4 w-4 shrink-0" />
            {!collapsed && "设置"}
          </Link>
          {/* 明暗切换：与设置同一行、位于其右侧 */}
          <button
            onClick={toggleTheme}
            className="flex h-8 w-8 shrink-0 items-center justify-center rounded-xl text-secondary transition-colors hover:bg-[var(--muted)] hover:text-[var(--foreground)]"
            title={theme === "dark" ? "切换到亮色模式" : "切换到暗夜模式"}
          >
            {theme === "dark" ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
          </button>
        </div>
        <RuntimeFooter collapsed={collapsed} />
        {!shared && !collapsed && (
          <div className="px-2 pt-2 text-[11px] text-muted font-mono">
            v{pkg.version} · learn with doing
          </div>
        )}
      </div>
    </aside>
  );
}
