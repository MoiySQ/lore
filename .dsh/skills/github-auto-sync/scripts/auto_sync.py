#!/usr/bin/env python3
"""Lore project auto-sync: stage this task's changes, commit, push to origin, verify remote.

Only uses the Python standard library. Intended to be run from the Lore repository
after a code/doc change has been verified, via the github-auto-sync skill.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

# Path segments that must never be committed, even if the caller passes --paths.
PROTECTED_SEGMENTS = {
    "node_modules",
    ".venv",
    "venv",
    "vendor",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    ".next",
    "release",
    "dist",
    "build",
    "logs",
    ".runs",
    "coverage",
    ".cache",
}
# Data directories holding user learning data / generated run artifacts.
PROTECTED_PREFIXES = (
    "Lore-app/lore-desktop/data/",
    "Lore-app/curriculum-engine/data/",
)
PROTECTED_SUFFIXES = (
    ".log",
    ".tsbuildinfo",
    ".pyc",
    ".pyo",
    ".db",
    ".sqlite",
    ".sqlite3",
    ".pem",
    ".key",
    ".p12",
    ".pfx",
    ".jks",
    ".keystore",
    ".env",
)
# Where new untracked files may live by default. Everything else (e.g. scratch
# directories such as xshell_lab/) is skipped unless explicitly listed via --paths.
ALLOWED_UNTRACKED_PREFIXES = (
    "Lore-app/",
    "docs/",
    "design-system/",
    ".github/",
    ".dsh/",
)
ROOT_ALLOWED_FILES = {
    "AGENTS.md",
    "README.md",
    ".gitignore",
    ".gitattributes",
    "启动桌面版.cmd",
}


def posix(path: str) -> str:
    p = path.replace("\\", "/")
    while p.startswith("./"):
        p = p[2:]
    return p


def is_protected(path: str) -> bool:
    p = posix(path).rstrip("/")
    if not p:
        return True
    name = p.rsplit("/", 1)[-1]
    if p.startswith(PROTECTED_PREFIXES):
        return True
    for seg in p.split("/"):
        if seg in PROTECTED_SEGMENTS or seg.startswith(".next-"):
            return True
    if name == ".env" or (name.startswith(".env.") and name != ".env.example"):
        return True
    if name.endswith(PROTECTED_SUFFIXES):
        return True
    if name in (".DS_Store", "Thumbs.db"):
        return True
    return False


def default_allowed_untracked(path: str) -> bool:
    p = posix(path)
    if "/" not in p:
        return p in ROOT_ALLOWED_FILES
    return p.startswith(ALLOWED_UNTRACKED_PREFIXES)


def protected_display(path: str) -> str:
    """Collapse an untracked protected file to its protected directory."""
    for prefix in PROTECTED_PREFIXES:
        if path.startswith(prefix):
            return prefix
    parts = path.split("/")
    for i, seg in enumerate(parts[:-1]):
        if seg in PROTECTED_SEGMENTS or seg.startswith(".next-"):
            return "/".join(parts[: i + 1]) + "/"
    return path


class GitError(RuntimeError):
    pass


def git(args, cwd, env=None, check=False):
    proc = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, env=env)
    out = proc.stdout.decode("utf-8", "replace")
    err = proc.stderr.decode("utf-8", "replace")
    if check and proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} 失败（退出码 {proc.returncode}）：{(err or out).strip()}")
    return proc.returncode, out, err


def read_status(root):
    """Return list of (xy, path, orig_path) from porcelain v1 -z output."""
    code, out, err = git(["status", "--porcelain=v1", "-z", "-uall"], root, check=True)
    fields = out.split("\0")
    entries = []
    i = 0
    while i < len(fields):
        rec = fields[i]
        i += 1
        if not rec:
            continue
        xy = rec[:2]
        path = rec[3:]
        orig = None
        if xy[0] in "RC" or xy[1] in "RC":
            if i < len(fields):
                orig = fields[i]
                i += 1
        entries.append((xy, posix(path), posix(orig) if orig else None))
    return entries


def select_entries(entries, explicit_paths, dry_run):
    if explicit_paths:
        norm = [posix(p).rstrip("/") for p in explicit_paths]
        for p in norm:
            if is_protected(p):
                raise GitError(f"拒绝暂存受保护路径：{p}")
        selected = []
        skipped = []
        for xy, path, orig in entries:
            hit = any(path == p or path.startswith(p + "/") for p in norm)
            if not hit and orig:
                hit = any(orig == p or orig.startswith(p + "/") for p in norm)
            if hit:
                if is_protected(path):
                    skipped.append({"path": path, "reason": "protected"})
                else:
                    selected.append({"xy": xy, "path": path, "orig": orig})
        return selected, skipped

    selected = []
    skipped = []
    for xy, path, orig in entries:
        if is_protected(path):
            item = {"path": protected_display(path) if xy == "??" else path, "reason": "protected"}
            if item not in skipped:
                skipped.append(item)
            continue
        if xy == "??":
            if default_allowed_untracked(path):
                selected.append({"xy": xy, "path": path, "orig": orig})
            else:
                top = path.split("/", 1)[0] + "/" if "/" in path else path
                item = {"path": top, "reason": "outside_project_roots"}
                if item not in skipped:
                    skipped.append(item)
            continue
        selected.append({"xy": xy, "path": path, "orig": orig})
    return selected, skipped


def discover_root(repo_arg):
    start = Path(repo_arg).resolve() if repo_arg else Path.cwd()
    code, out, err = git(["rev-parse", "--show-toplevel"], start)
    if code != 0 or not out.strip():
        raise GitError(f"当前目录不是 git 仓库：{start}（{(err or '').strip()}）")
    return Path(out.strip().splitlines()[0]).resolve()


def current_branch(root):
    code, out, err = git(["symbolic-ref", "--quiet", "--short", "HEAD"], root)
    if code != 0 or not out.strip():
        raise GitError("当前处于分离头指针状态，无法确定要推送的分支。")
    return out.strip()


def upstream_info(root, branch):
    code, name_out, _ = git(["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"], root)
    if code != 0 or not name_out.strip():
        return None, 0
    code, count_out, _ = git(["rev-list", "--count", "@{u}..HEAD"], root)
    ahead = int(count_out.strip()) if code == 0 and count_out.strip().isdigit() else 0
    return name_out.strip(), ahead


def network_env():
    """Apply Windows' current HTTPS proxy only to GitHub in child Git processes."""
    env = os.environ.copy()
    env["GIT_TERMINAL_PROMPT"] = "0"
    if hasattr(urllib.request, "getproxies_registry"):
        proxy = urllib.request.getproxies_registry().get("https")
        if proxy and not urllib.request.proxy_bypass_registry("github.com"):
            index = int(env.get("GIT_CONFIG_COUNT", "0"))
            env[f"GIT_CONFIG_KEY_{index}"] = "http.https://github.com/.proxy"
            env[f"GIT_CONFIG_VALUE_{index}"] = proxy
            env["GIT_CONFIG_COUNT"] = str(index + 1)
    return env


def remote_branch_sha(root, branch, env, attempts=3):
    for attempt in range(1, attempts + 1):
        code, out, err = git(["ls-remote", "origin", f"refs/heads/{branch}"], root, env=env)
        if code == 0:
            parts = out.strip().split()
            return (parts[0] if parts else None), None
        if attempt < attempts:
            time.sleep(attempt)
    return None, (err or "").strip() or "git ls-remote 失败"


def emit(result, as_json):
    if as_json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
        return
    status = result.get("status")
    print(f"[github-auto-sync] status={status} branch={result.get('branch')} commit={result.get('commit')}")
    if result.get("message"):
        print(f"[github-auto-sync] message={result.get('message')}")
    files = result.get("committed_files") or []
    if files:
        print(f"[github-auto-sync] committed_files({len(files)}):")
        for f in files:
            print(f"  - {f}")
    skipped = result.get("skipped") or []
    if skipped:
        print(f"[github-auto-sync] skipped({len(skipped)}):")
        for item in skipped:
            print(f"  - {item['path']} ({item['reason']})")
    if result.get("pushed") is not None:
        print(f"[github-auto-sync] pushed={result.get('pushed')} remote_verified={result.get('remote_verified')} remote_sha={result.get('remote_sha')}")
    if result.get("push_error"):
        print(f"[github-auto-sync] push_error={result.get('push_error')}")
    if result.get("error"):
        print(f"[github-auto-sync] error={result.get('error')}")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Lore auto-sync: commit this task's changes and push to origin, then verify remote.")
    parser.add_argument("-m", "--message", default="", help="Commit message (required when there are changes to commit).")
    parser.add_argument("--paths", nargs="+", action="extend", default=None, help="Only stage these files/directories (relative to repo root).")
    parser.add_argument("--dry-run", action="store_true", help="Show selection without staging, committing or pushing.")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON.")
    parser.add_argument("--max-push-attempts", type=int, default=3, help="Push retry attempts (default 3).")
    parser.add_argument("--repo", default=None, help="Repository root (default: discover from cwd).")
    args = parser.parse_args(argv)

    try:
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

    result = {
        "status": "error",
        "branch": None,
        "commit": None,
        "message": args.message.strip(),
        "committed_files": [],
        "skipped": [],
        "pushed": False,
        "remote_sha": None,
        "remote_verified": False,
        "push_error": None,
        "error": None,
    }

    try:
        root = discover_root(args.repo)
    except GitError as exc:
        result["error"] = str(exc)
        emit(result, args.json)
        return 3

    try:
        branch = current_branch(root)
        result["branch"] = branch
    except GitError as exc:
        result["error"] = str(exc)
        emit(result, args.json)
        return 3

    try:
        entries = read_status(root)
        selected, skipped = select_entries(entries, args.paths, args.dry_run)
        result["skipped"] = skipped
    except GitError as exc:
        result["error"] = str(exc)
        emit(result, args.json)
        return 2

    code, head_out, _ = git(["rev-parse", "HEAD"], root)
    head_before = head_out.strip() if code == 0 else None
    result["commit"] = head_before

    if args.dry_run:
        result["status"] = "dry-run"
        result["selected"] = selected
        upstream, ahead = upstream_info(root, branch)
        result["upstream"] = upstream
        result["ahead"] = ahead
        emit(result, args.json)
        return 0

    if selected and not args.message.strip():
        result["error"] = "缺少提交信息：有改动需要提交时请用 --message/-m 提供（Conventional Commits 风格）。"
        result["skipped"] = skipped
        emit(result, args.json)
        return 2

    # Reset any stale staging so only the selected paths are committed.
    git(["reset", "-q"], root)

    head_after = head_before
    if selected:
        add_paths = []
        for item in selected:
            add_paths.append(item["path"])
            if item["orig"]:
                add_paths.append(item["orig"])
        code, out, err = git(["add", "-A", "--", *add_paths], root)
        if code != 0:
            result["error"] = f"git add 失败：{(err or out).strip()}"
            emit(result, args.json)
            return 2
        code, out, err = git(["diff", "--cached", "--check"], root)
        if code != 0:
            git(["reset", "-q"], root)
            result["error"] = f"git diff --cached --check 未通过（已取消暂存）：{(out or err).strip()}"
            emit(result, args.json)
            return 2
        code, out, _ = git(["diff", "--cached", "--name-only", "-z"], root)
        staged = [posix(p) for p in out.split("\0") if p]
        if not staged:
            result["new_commit"] = False
        else:
            code, out, err = git(["commit", "-m", args.message.strip()], root)
            if code != 0:
                result["error"] = f"git commit 失败：{(err or out).strip()}"
                emit(result, args.json)
                return 2
            code, out, _ = git(["rev-parse", "HEAD"], root)
            result["commit"] = out.strip()
            result["committed_files"] = staged
            result["new_commit"] = True
            head_after = result["commit"]
    else:
        result["new_commit"] = False

    upstream, ahead = upstream_info(root, branch)
    needs_push = bool(result.get("new_commit")) or ahead > 0 or upstream is None

    env = network_env()
    if not needs_push:
        code, out, _ = git(["log", "-1", "--pretty=%s"], root)
        result["message"] = out.strip()
        result["status"] = "nothing_to_commit" if not selected else "up_to_date"
        result["pushed"] = False

    # Push with retries. Keep the local commit even if the network is unavailable.
    attempts = max(1, args.max_push_attempts) if needs_push else 0
    pushed = False
    last_error = ""
    for attempt in range(1, attempts + 1):
        code, out, err = git(["push", "-u", "origin", "HEAD"], root, env=env)
        if code == 0:
            pushed = True
            break
        last_error = (err or out).strip()
        if attempt < attempts:
            time.sleep(min(2 * attempt, 8))
    result["pushed"] = pushed
    result["push_error"] = last_error if needs_push and not pushed else None

    if needs_push and not pushed:
        result["status"] = "push_failed"
        result["error"] = last_error
        emit(result, args.json)
        return 2

    remote_sha, rem_err = remote_branch_sha(root, branch, env, attempts=3)
    result["remote_sha"] = remote_sha
    verified = remote_sha is not None and remote_sha == head_after
    result["remote_verified"] = verified
    if not verified:
        result["status"] = "remote_mismatch" if remote_sha else "remote_unverified"
        result["error"] = rem_err or (
            f"远端分支 {branch} 指向 {remote_sha}，与本地 HEAD {head_after} 不一致"
        )
        emit(result, args.json)
        return 2

    if pushed:
        result["status"] = "synced"
    emit(result, args.json)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
