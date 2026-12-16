"use client";

import { useEffect, useState, type FormEvent } from "react";
import { useRuntime } from "@/components/Runtime";
import { Action, LearningError } from "@/components/LearningUI";

type SyncAction = "auto" | "upload" | "download";
type Settings = {url: string; username: string; password_set: boolean; last_sync: string | null};
type Changes = {added: number; modified: number; removed: number};
type SyncResult =
  | {result: "uploaded" | "downloaded" | "unchanged"; last_sync: string; backup?: string | null}
  | {result: "conflict"; local: string; remote: string | null; backup_dir?: string;
      changes?: Partial<Record<(typeof categories)[number][0], Changes | null>> & {unlisted?: boolean}};

const categories = [
  ["courses", "课程"], ["sessions", "会话"], ["attachments", "附件"], ["submissions", "作答"],
  ["drafts", "草稿"], ["positions", "阅读位置"], ["practice_reviews", "复习记录"],
  ["practice_review_additions", "加入复习记录"],
] as const;

const outcomes = {
  uploaded: "已上传本机学习数据。",
  downloaded: "已下载云端学习数据，下载前的本机数据已备份。",
  unchanged: "两端学习数据一致。",
};

async function request<T>(route: string, method = "GET", body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch("/api/desktop-sync/" + route, {
    method, signal, cache: "no-store", headers: {"Content-Type": "application/json"},
    body: body ? JSON.stringify(body) : undefined,
  });
  const data = await response.json().catch(() => null);
  if (!response.ok || !data || typeof data !== "object" || Array.isArray(data)) {
    throw Error(typeof data?.detail === "string" && data.detail.trim() ? data.detail : "同步服务暂时不可用。");
  }
  return data as T;
}

export default function SyncSettingsPage() {
  const {desktop, capabilities} = useRuntime();
  const syncEnabled = capabilities?.sync ?? desktop;
  const [saved, setSaved] = useState<Settings>();
  const [loadAttempt, retryLoad] = useState(0);
  const [loadError, setLoadError] = useState("");
  const [url, setUrl] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [pending, setPending] = useState<SyncAction | "save" | "test" | null>(null);
  const busy = pending !== null;
  const [error, setError] = useState("");
  const [message, setMessage] = useState("");
  const [conflict, setConflict] = useState<Extract<SyncResult, {result: "conflict"}>>();

  useEffect(() => {
    if (!syncEnabled) return;
    const controller = new AbortController();
    request<Settings>("settings", "GET", undefined, controller.signal).then(settings => {
      if (controller.signal.aborted) return;
      setSaved(settings);
      setUrl(settings.url);
      setUsername(settings.username);
    }).catch(err => {if (!controller.signal.aborted) setLoadError(err.message);});
    return () => controller.abort();
  }, [syncEnabled, loadAttempt]);

  async function run(name: SyncAction | "save" | "test", action: () => Promise<void>) {
    if (busy) return;
    setPending(name);
    setError("");
    setMessage("");
    try {
      await action();
    } catch (err) {
      setError(err instanceof Error ? err.message : "操作未完成，请重试。");
    } finally {
      setPending(null);
    }
  }

  function save(event: FormEvent) {
    event.preventDefault();
    void run("save", async () => {
      const settings = await request<Settings>("settings", "PUT", {url, username, password: password || null});
      setSaved(settings);
      setUrl(settings.url);
      setUsername(settings.username);
      setPassword("");
      setConflict(undefined);
      setMessage("WebDAV 设置已保存。");
    });
  }

  function sync(choice: SyncAction) {
    if (choice !== "auto" && !window.confirm(choice === "upload"
      ? "将本机学习数据上传为云端版本？当前云端文件会先备份到本机。"
      : "应用云端学习数据？当前本机资料会先备份。")) return;
    void run(choice, async () => {
      const result = await request<SyncResult>("run", "POST", {
        choice, expected_local: conflict?.local, expected_remote: conflict?.remote,
      });
      if (result.result === "conflict") setConflict(result);
      else {
        setConflict(undefined);
        setSaved(current => current ? {...current, last_sync: result.last_sync} : current);
        setMessage(outcomes[result.result] + (result.backup ? ` 备份位置 ${result.backup}` : ""));
        if (result.result === "downloaded") window.dispatchEvent(new Event("studymate-sync-applied"));
      }
    });
  }

  if (!syncEnabled) return <p className="p-6">请从 Lore 桌面应用打开云同步设置。</p>;
  const dirty = url !== saved?.url || username !== saved?.username || !!password;
  const ready = !!saved?.url && !dirty && (!saved.username || saved.password_set);
  const field = "mt-1 w-full rounded-lg border border-[var(--border)] bg-transparent px-3 py-2";
  return <section className="settings-content max-w-2xl space-y-5" aria-labelledby="sync-title">
    <header>
      <h1 id="sync-title" className="settings-title">云同步</h1>
      <p className="mt-2 text-sm leading-6 opacity-75">使用自己的 WebDAV 目录在设备间同步课程、对话、附件和作答。每台设备连接同一个同步目录。</p>
    </header>
    {!saved && (loadError
      ? <div className="flex flex-wrap items-center gap-2">
          <LearningError text={loadError} modelSettings={false}/>
          <Action tone="subtle" onClick={() => {setLoadError(""); retryLoad(attempt => attempt + 1);}}>重新加载设置</Action>
        </div>
      : <p role="status">正在加载同步设置…</p>)}
    <form onSubmit={save} className="grid gap-4 rounded-xl border border-[var(--border)] p-4">
      <label className="text-sm">WebDAV 目录地址
        <input className={field} type="url" required value={url} onChange={e => setUrl(e.target.value)}
          disabled={busy || !saved} placeholder="https://example.com/dav/studymate/" />
      </label>
      <label className="text-sm">WebDAV 用户名
        <input className={field} autoComplete="off" value={username} onChange={e => setUsername(e.target.value)} disabled={busy || !saved}/>
      </label>
      <label className="text-sm">WebDAV 密码或应用令牌
        <input className={field} type="password" autoComplete="new-password" value={password}
          onChange={e => setPassword(e.target.value)} disabled={busy || !saved}
          placeholder={saved?.password_set ? "本次启动已设置" : "仅在本次启动期间保留"}/>
      </label>
      <div className="flex flex-wrap gap-2">
        <Action type="submit" busy={pending === "save"} disabled={busy || !saved}>保存设置</Action>
        <Action type="button" tone="subtle" busy={pending === "test"} disabled={busy || !ready} onClick={() => void run("test", async () => {
          await request("test", "POST");
          setMessage("WebDAV 目录可访问。");
        })}>测试连接</Action>
      </div>
    </form>
    <div className="flex flex-wrap items-center gap-3">
      <Action busy={pending === "auto"} disabled={busy || !ready} onClick={() => sync("auto")}>立即同步</Action>
      {saved?.last_sync && <span className="text-sm opacity-70">上次同步 {new Date(saved.last_sync).toLocaleString()}</span>}
    </div>
    {conflict && <section className="rounded-xl border border-[var(--border)] p-4 text-sm" aria-label="同步冲突">
      <p role="status">本机和云端学习数据不同，需要选择要保留的版本。</p>
      {conflict.changes && <div className="mt-3 overflow-x-auto">
        <table className="w-full text-left">
          <caption className="mb-2 text-left opacity-70">应用云端版本时相对本机的变化</caption>
          <thead><tr><th scope="col">内容</th><th scope="col">新增</th><th scope="col">修改</th><th scope="col">移除</th></tr></thead>
          <tbody>{categories.map(([key, label]) => {
            const counts = conflict.changes?.[key];
            return <tr key={key}>
              <th scope="row" className="py-1 font-normal">{label}</th>
              <td>{counts?.added ?? "—"}</td><td>{counts?.modified ?? "—"}</td><td>{counts?.removed ?? "—"}</td>
            </tr>;
          })}</tbody>
        </table>
      </div>}
      {conflict.changes?.unlisted && <p className="mt-2 font-medium">还有未列出的变化。</p>}
      {conflict.changes && <p className="mt-2 opacity-75">
        使用云端版本会替换本机学习数据。使用本机版本会替换云端快照，此时表中的新增与移除方向相反。
      </p>}
      {conflict.backup_dir && <p className="mt-2 break-all opacity-70">备份目录 {conflict.backup_dir}</p>}
      <div className="mt-3 flex flex-wrap gap-2">
        <Action tone="subtle" busy={pending === "upload"} disabled={busy || !ready} onClick={() => sync("upload")}>使用本机版本</Action>
        {conflict.remote !== null && <Action tone="subtle" busy={pending === "download"} disabled={busy || !ready} onClick={() => sync("download")}>使用云端版本</Action>}
      </div>
    </section>}
    {message && <p role="status" className="break-words text-sm">{message}</p>}
    <LearningError text={error} modelSettings={false}/>
    <p className="text-sm opacity-65">模型密钥和 WebDAV 凭据保存在本机。首次同步前请确认目录属于你。</p>
  </section>;
}
