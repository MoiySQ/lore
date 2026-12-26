#!/usr/bin/env python3
"""Lore desktop release helper: version bump, local checks, packaging, tag, publish, CI, verify.

Standard library only. Token comes from `git credential fill` and is never printed.
"""
from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

REPO = os.environ.get("LORE_RELEASE_REPO", "MoiySQ/lore")
WORKFLOW = "desktop-ci.yml"
SEMVER = re.compile(r"^(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)\.(?:0|[1-9]\d*)$")


def find_root() -> Path:
    here = Path(__file__).resolve()
    for cand in [here.parents[4], *here.parents]:
        if (cand / "Lore-app" / "lore-desktop" / "desktop" / "check-version.cjs").exists():
            return cand
    for cand in [Path.cwd(), *Path.cwd().parents]:
        if (cand / "Lore-app" / "lore-desktop" / "desktop" / "check-version.cjs").exists():
            return cand
    raise SystemExit("找不到 Lore 仓库根目录（缺少 Lore-app/lore-desktop/desktop/check-version.cjs）")


ROOT = find_root()
DESKTOP = ROOT / "Lore-app" / "lore-desktop"
BACKEND = DESKTOP / "backend"
FRONTEND = DESKTOP / "frontend"
RELEASE_DIR = DESKTOP / "desktop" / "release"
INSTALLER = RELEASE_DIR / "Lore-Setup.exe"
PORTABLE_DIR = RELEASE_DIR / "Lore"
NOTES_DIR = ROOT / "docs" / "releases"
NPM = "npm.cmd" if os.name == "nt" else "npm"
NPX = "npx.cmd" if os.name == "nt" else "npx"


def normalize_version(raw: str) -> str:
    ver = raw.strip()
    if ver.startswith("v"):
        ver = ver[1:]
    if not SEMVER.match(ver):
        raise SystemExit(f"版本号必须为 x.y.z（无前导零）：{raw}")
    return ver


def read_text(path: Path) -> str:
    with open(path, "r", encoding="utf-8", newline="") as fh:
        return fh.read()


def write_text(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(text)


def run(cmd, cwd=None, env=None, capture=False, check=True):
    printable = " ".join(str(c) for c in cmd)
    print(f"$ {printable}", flush=True)
    merged = os.environ.copy()
    if env:
        merged.update(env)
    if capture:
        proc = subprocess.run(
            cmd, cwd=str(cwd) if cwd else None, env=merged, text=True,
            encoding="utf-8", errors="replace", stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        )
        if proc.stdout:
            print(proc.stdout.rstrip())
        if check and proc.returncode != 0:
            raise SystemExit(f"命令失败（exit {proc.returncode}）：{printable}")
        return proc
    proc = subprocess.run(cmd, cwd=str(cwd) if cwd else None, env=merged)
    if check and proc.returncode != 0:
        raise SystemExit(f"命令失败（exit {proc.returncode}）：{printable}")
    return proc


def npm_env(extra: Optional[dict] = None) -> dict:
    env = {"NEXT_TELEMETRY_DISABLED": "1"}
    if extra:
        env.update(extra)
    return env


def backend_python() -> str:
    for rel in ("backend/.venv/Scripts/python.exe", "backend/.venv/bin/python"):
        cand = DESKTOP / rel
        if cand.exists():
            return str(cand)
    return sys.executable


def git_capture(args, cwd=None, check=True) -> str:
    proc = subprocess.run(
        ["git", *args], cwd=str(cwd or ROOT), text=True, encoding="utf-8", errors="replace",
        stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if check and proc.returncode != 0:
        raise SystemExit(f"git {' '.join(args)} 失败：{proc.stderr.strip() or proc.stdout.strip()}")
    return proc.stdout.strip()


def github_token() -> str:
    proc = subprocess.run(
        ["git", "credential", "fill"], cwd=str(ROOT), text=True, encoding="utf-8",
        input="protocol=https\nhost=github.com\n\n", stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    if proc.returncode != 0:
        raise SystemExit(f"git credential fill 失败：{proc.stderr.strip()}")
    for line in proc.stdout.splitlines():
        if line.startswith("password="):
            token = line.split("=", 1)[1].strip()
            if token:
                return token
    raise SystemExit("git credential fill 未返回 github.com 密码/token")


def api(method: str, url: str, token: Optional[str] = None, payload=None, raw: Optional[bytes] = None,
        content_type: Optional[str] = None, soft: bool = False, timeout: int = 120):
    headers = {
        "User-Agent": "lore-release-skill",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if payload is not None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = content_type or "application/json; charset=utf-8"
    elif raw is not None:
        headers["Content-Type"] = content_type or "application/octet-stream"
    elif method in ("POST", "PATCH"):
        raw = b""
        headers["Content-Type"] = content_type or "application/json; charset=utf-8"
    req = urllib.request.Request(url, data=raw, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            body = resp.read()
            if not body:
                return resp.status, None
            text = body.decode("utf-8", errors="replace")
            try:
                return resp.status, json.loads(text)
            except ValueError:
                return resp.status, text
    except urllib.error.HTTPError as err:
        body = err.read().decode("utf-8", errors="replace")
        if soft:
            return err.code, body
        raise SystemExit(f"GitHub API {method} {url} 失败：HTTP {err.code} {body[:600]}")
    except urllib.error.URLError as err:
        raise SystemExit(f"GitHub API {method} {url} 网络错误：{err.reason}")


def local_manifest() -> dict:
    info = {"installer_exists": INSTALLER.exists(), "portable_exists": PORTABLE_DIR.exists()}
    if INSTALLER.exists():
        data = INSTALLER.read_bytes()
        info["installer_bytes"] = len(data)
        info["installer_mib"] = len(data) / (1024 * 1024)
        info["installer_sha256"] = hashlib.sha256(data).hexdigest().upper()
    if PORTABLE_DIR.exists():
        total = 0
        count = 0
        for path in PORTABLE_DIR.rglob("*"):
            if path.is_file():
                total += path.stat().st_size
                count += 1
        info["portable_bytes"] = total
        info["portable_mib"] = total / (1024 * 1024)
        info["portable_files"] = count
    return info


# ---------------------------------------------------------------- bump
def _replace_versions_once(text: str, old: str, new: str, count: int, path: Path) -> str:
    pattern = re.compile(r'("version"\s*:\s*")' + re.escape(old) + r'(")')
    updated, replaced = pattern.subn(lambda m: m.group(1) + new + m.group(2), text, count=count)
    if replaced != count:
        raise SystemExit(f"{path}: 期望替换 {count} 处 version=\"{old}\"，实际 {replaced} 处")
    return updated


def cmd_bump(args) -> int:
    new = normalize_version(args.version)
    desktop_pkg = DESKTOP / "desktop" / "package.json"
    old = json.loads(read_text(desktop_pkg))["version"]
    if old == new:
        print(f"版本已经是 {new}，无需修改")
        run(["node", "desktop/check-version.cjs"], cwd=DESKTOP)
        return 0

    edits: dict[Path, str] = {}

    for rel in ("desktop/package.json", "frontend/package.json"):
        path = DESKTOP / rel
        text = read_text(path)
        if json.loads(text).get("version") != old:
            raise SystemExit(f"{path} 当前版本不是 {old}，请先统一版本或手动检查")
        edits[path] = _replace_versions_once(text, old, new, 1, path)

    for rel in ("desktop/package-lock.json", "frontend/package-lock.json"):
        path = DESKTOP / rel
        text = read_text(path)
        lock = json.loads(text)
        if lock.get("version") != old or lock.get("packages", {}).get("", {}).get("version") != old:
            raise SystemExit(f"{path} 顶层/packages[\"\"] 版本不是 {old}")
        edits[path] = _replace_versions_once(text, old, new, 2, path)

    tauri = DESKTOP / "desktop/src-tauri/tauri.conf.json"
    text = read_text(tauri)
    if json.loads(text).get("version") != old:
        raise SystemExit(f"{tauri} 当前版本不是 {old}")
    edits[tauri] = _replace_versions_once(text, old, new, 1, tauri)

    cargo_toml = DESKTOP / "desktop/src-tauri/Cargo.toml"
    text = read_text(cargo_toml)
    parts = re.split(r"(?m)^(?=\[)", text, maxsplit=1)
    if len(parts) != 2 or not parts[1].startswith("[package]"):
        raise SystemExit(f"{cargo_toml} 结构不符合预期：找不到 [package] 段")
    match = re.search(r'(?m)^(version\s*=\s*")([^"]+)(")', parts[1])
    if not match or match.group(2) != old:
        raise SystemExit(f"{cargo_toml} [package] version 不是 {old}")
    parts[1] = parts[1][:match.start()] + match.group(1) + new + match.group(3) + parts[1][match.end():]
    edits[cargo_toml] = "".join(parts)

    cargo_lock = DESKTOP / "desktop/src-tauri/Cargo.lock"
    text = read_text(cargo_lock)
    chunks = text.split("[[package]]")
    found = False
    for idx, chunk in enumerate(chunks):
        if re.search(r'(?m)^name = "lore-desktop"\s*$', chunk):
            match = re.search(r'(?m)^(version\s*=\s*")([^"]+)(")', chunk)
            if not match or match.group(2) != old:
                raise SystemExit(f"{cargo_lock} lore-desktop 包版本不是 {old}")
            chunks[idx] = chunk[:match.start()] + match.group(1) + new + match.group(3) + chunk[match.end():]
            found = True
            break
    if not found:
        raise SystemExit(f"{cargo_lock} 找不到 name = \"lore-desktop\" 包")
    edits[cargo_lock] = "[[package]]".join(chunks)

    for path in edits:
        print(f"  update {path.relative_to(ROOT)}")
    if args.dry_run:
        print("dry-run：未写入任何文件")
        return 0
    for path, text in edits.items():
        write_text(path, text)
    run(["node", "desktop/check-version.cjs"], cwd=DESKTOP)
    print(f"版本已统一为 {new}（7 个文件）；记得同步 docs/releases/v{new}.md 并提交推送")
    return 0


# ---------------------------------------------------------------- check
def cmd_check(args) -> int:
    steps = []

    def step(name, fn):
        start = time.monotonic()
        print(f"\n=== [{len(steps) + 1}] {name} ===", flush=True)
        fn()
        elapsed = time.monotonic() - start
        steps.append((name, elapsed))
        print(f"--- {name}: OK ({elapsed:.1f}s)", flush=True)

    py = backend_python()
    browser = args.browser
    e2e_env = npm_env({"LORE_TEST_STATIC": "1"})
    if browser == "edge":
        e2e_env["LORE_TEST_EDGE"] = "1"
    elif browser == "chromium":
        e2e_env.pop("LORE_TEST_EDGE", None)

    step("版本一致性", lambda: run(["node", "desktop/check-version.cjs"], cwd=DESKTOP))
    step("发布脚本自测", lambda: run([py, ".dsh/skills/lore-release/scripts/test_release.py"], cwd=ROOT))
    step("课程审计自测", lambda: run([py, ".dsh/skills/lore-course-quality/scripts/test_audit_course.py"], cwd=ROOT))
    step("后端语法检查", lambda: run([py, "-m", "compileall", "-q", "app"], cwd=BACKEND))
    if not args.quick:
        step("课程引擎 pytest", lambda: run([py, "-m", "pytest", "-q", "tests"], cwd=DESKTOP.parent / "curriculum-engine"))
        step("后端 pytest", lambda: run([py, "-m", "pytest", "-q", "tests"], cwd=BACKEND))
    step("前端严格类型检查", lambda: run(
        [NPX, "tsc", "--noEmit", "--incremental", "false", "--noUnusedLocals", "--noUnusedParameters"],
        cwd=FRONTEND, env=npm_env()))
    step("前端 lint", lambda: run([NPM, "run", "lint"], cwd=FRONTEND, env=npm_env()))
    step("前端组件测试", lambda: run([NPM, "run", "test:component"], cwd=FRONTEND, env=npm_env()))
    step("前端生产构建（含静态导出）", lambda: run(
        ["node", "-e", 'require("../desktop/build.cjs").buildFrontend()'], cwd=FRONTEND, env=npm_env()))
    if args.e2e:
        step("桌面端到端冒烟（kind=desktop）", lambda: run(
            [NPM, "run", "test:e2e:desktop"], cwd=FRONTEND, env=e2e_env))

    print("\n=== 检查汇总 ===")
    for name, elapsed in steps:
        print(f"  OK  {elapsed:7.1f}s  {name}")
    return 0


# ---------------------------------------------------------------- build
def cmd_build(args) -> int:
    run([NPM, "run", "pack", "--prefix", "desktop"], cwd=DESKTOP, env=npm_env())
    if not INSTALLER.exists() or not PORTABLE_DIR.exists():
        raise SystemExit(f"打包后未找到产物：{INSTALLER} / {PORTABLE_DIR}")
    if not args.skip_smoke:
        run(["node", "desktop/tests/smoke.cjs", "--release"], cwd=DESKTOP)
        run(["node", "desktop/tests/packaged-smoke.cjs"], cwd=DESKTOP)
    if args.with_windows_ci:
        run(["pwsh", "-NoProfile", "-File", "desktop/tests/windows-ci.ps1"], cwd=DESKTOP)
    print("\n构建完成，产物摘要：")
    print_manifest(local_manifest())
    return 0


def print_manifest(info: dict) -> None:
    if info.get("installer_exists"):
        print(
            f"| 安装包大小 | {info['installer_bytes']:,} 字节（约 {info['installer_mib']:.2f} MiB） |\n"
            f"| SHA-256 | `{info['installer_sha256']}` |"
        )
    else:
        print("  (未找到 Lore-Setup.exe)")
    if info.get("portable_exists"):
        print(
            f"| 免安装目录大小 | {info['portable_bytes']:,} 字节"
            f"（约 {info['portable_mib']:.2f} MiB，{info['portable_files']:,} 个文件） |"
        )
    else:
        print("  (未找到免安装目录 desktop/release/Lore)")


# ---------------------------------------------------------------- manifest
def cmd_manifest(args) -> int:
    ver = normalize_version(args.version) if args.version else None
    info = local_manifest()
    print("| 项目 | 值 |\n| --- | --- |")
    print("| 安装包文件名 | `Lore-Setup.exe` |")
    print_manifest(info)
    if ver:
        notes = NOTES_DIR / f"v{ver}.md"
        if not info.get("installer_exists"):
            return 1
        if not notes.exists():
            print(f"\n没有找到发布说明：{notes}")
            return 1
        ok = notes_match_installer(read_text(notes), info["installer_bytes"], info["installer_sha256"])
        print(f"\n发布说明 {notes.relative_to(ROOT)} 中的大小与 SHA-256 {'一致' if ok else '不一致或缺失，请更新校验表'}")
        if not ok:
            return 1
    return 0


# ---------------------------------------------------------------- tag
def remote_tag_commit(tag: str) -> Optional[str]:
    out = git_capture(["ls-remote", "origin", f"refs/tags/{tag}", f"refs/tags/{tag}^{{}}"])
    peeled = None
    plain = None
    for line in out.splitlines():
        sha, ref = line.split("\t", 1)
        if ref.endswith("^{}"):
            peeled = sha
        elif ref == f"refs/tags/{tag}":
            plain = sha
    return peeled or plain


def cmd_tag(args) -> int:
    ver = normalize_version(args.version)
    tag = f"v{ver}"
    checked = run(["node", "desktop/check-version.cjs"], cwd=DESKTOP, capture=True)
    if checked.stdout.strip() != tag:
        raise SystemExit(f"check-version 输出为 {checked.stdout.strip()}，与目标标签 {tag} 不一致")
    dirty = git_capture(["status", "--porcelain", "--untracked-files=no"])
    if dirty and not args.allow_dirty:
        raise SystemExit("工作区有未提交修改；请先提交推送（或显式 --allow-dirty）")
    head = git_capture(["rev-parse", "HEAD"])
    if not args.allow_not_main:
        remote_main = git_capture(["ls-remote", "origin", "refs/heads/main"]).split()[0]
        if remote_main != head:
            raise SystemExit(
                f"当前 HEAD {head[:10]} 与 origin/main {remote_main[:10]} 不一致；请先把提交推到 main（或 --allow-not-main）"
            )
    local_tag = git_capture(["rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}"], check=False)
    remote_before = remote_tag_commit(tag)
    push_options = []
    if (local_tag and local_tag != head) or (remote_before and remote_before != head):
        if not args.move:
            raise SystemExit(f"标签 {tag} 指向其他提交。仅本次尚未发布时可用 --move")
        token = github_token()
        base = f"https://api.github.com/repos/{REPO}"
        if remote_before and remote_before != head:
            # Lease the raw ref, not the peeled commit of an annotated tag.
            _, ref = api("GET", f"{base}/git/ref/tags/{tag}", token)
            push_options = [f"--force-with-lease=refs/tags/{tag}:{ref['object']['sha']}"]
        status, _ = api("GET", f"{base}/releases/tags/{tag}", token, soft=True)
        if status != 404:
            raise SystemExit(f"{tag} 已发布或无法确认未发布（HTTP {status}），拒绝移动标签")
    if local_tag and local_tag != head:
        run(["git", "tag", "-f", "-a", tag, "-m", f"Release {tag}", head], cwd=ROOT)
    elif not local_tag:
        run(["git", "tag", "-a", tag, "-m", f"Release {tag}", head], cwd=ROOT)
    if remote_before == head:
        print(f"远端标签 {tag} 已指向 {head[:10]}，无需推送")
        return 0
    run(["git", "push", *push_options, "origin", f"refs/tags/{tag}"], cwd=ROOT)
    if remote_tag_commit(tag) != head:
        raise SystemExit(f"推送后远端标签 {tag} 未指向 {head[:10]}")
    print(f"标签 {tag} 已推送并指向 {head[:10]}")
    return 0


# ---------------------------------------------------------------- publish
def notes_match_installer(notes: str, size, digest) -> bool:
    sizes = re.findall(r"(?m)^\|\s*安装包大小\s*\|\s*([0-9,]+)\s*字节", notes)
    hashes = re.findall(r"(?m)^\|\s*SHA-256\s*\|\s*`?([0-9a-fA-F]{64})`?\s*\|", notes)
    return (len(sizes) == len(hashes) == 1 and sizes[0].replace(",", "") == str(size)
            and hashes[0].lower() == (digest or "").lower())


def notes_match_tag(notes: str, tag: str) -> bool:
    original = git_capture(["show", f"refs/tags/{tag}:docs/releases/{tag}.md"], check=False)
    return bool(original) and original.replace("\r\n", "\n") == notes.replace("\r\n", "\n").strip()


def cmd_publish(args) -> int:
    ver = normalize_version(args.version)
    tag = f"v{ver}"
    notes_path = Path(args.notes_file).resolve() if args.notes_file else NOTES_DIR / f"{tag}.md"
    if not notes_path.exists():
        raise SystemExit(f"缺少发布说明：{notes_path}")
    notes = read_text(notes_path).replace("\r\n", "\n")
    if not INSTALLER.exists():
        raise SystemExit(f"缺少安装包：{INSTALLER}；请先运行 build")
    info = local_manifest()
    if not notes_match_installer(notes, info["installer_bytes"], info["installer_sha256"]):
        raise SystemExit("发布说明中的大小或 SHA-256 与本地安装包不一致，请更新校验表")
    local_tag = git_capture(["rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}"], check=False)
    if not local_tag:
        raise SystemExit(f"本地缺少标签 {tag}；请先运行 tag {ver}")
    if not notes_match_tag(notes, tag):
        raise SystemExit(f"发布说明与 {tag} 标签提交中的说明不一致，拒绝发布")
    remote_tag = remote_tag_commit(tag)
    if remote_tag != local_tag:
        raise SystemExit(f"远端标签 {tag} 指向 {remote_tag}，本地为 {local_tag}；请先运行 tag {ver} 推送标签")

    if args.dry_run:
        print(f"[dry-run] 将发布 release {tag}，说明文件 {notes_path.relative_to(ROOT)}")
        print(f"[dry-run] 安装包 SHA-256 {info['installer_sha256']}，大小 {info['installer_bytes']:,} 字节")
        print("[dry-run] 未调用 GitHub API")
        return 0

    token = github_token()
    base = f"https://api.github.com/repos/{REPO}"
    status, release = api("GET", f"{base}/releases/tags/{tag}", token, soft=True)
    if status == 200 and isinstance(release, dict):
        release_id = release["id"]
        if (release.get("body") or "").replace("\r\n", "\n").strip() != notes.strip() or release.get("name") != f"Lore {tag}":
            if release.get("draft") is not True:
                raise SystemExit(f"{tag} 已发布，禁止覆盖标题或正文。修复请升级补丁版本")
            print(f"更新 release 说明：{tag}")
            api("PATCH", f"{base}/releases/{release_id}", token,
                payload={"name": f"Lore {tag}", "body": notes})
        else:
            print(f"release 已存在且说明一致：{tag}")
    elif status == 404:
        print(f"创建 release：{tag}")
        status, release = api("POST", f"{base}/releases", token, payload={
            "tag_name": tag,
            "name": f"Lore {tag}",
            "body": notes,
            "draft": False,
            "prerelease": False,
        })
        release_id = release["id"]
    else:
        raise SystemExit(f"查询 release 失败：HTTP {status} {str(release)[:300]}")

    asset_name = INSTALLER.name
    digest = f"sha256:{info['installer_sha256'].lower()}"
    assets = release.get("assets") or []
    existing = next((a for a in assets if a.get("name") == asset_name), None)
    need_upload = False
    if existing is None:
        need_upload = True
        print(f"上传资产：{asset_name}")
    else:
        same_size = existing.get("size") == info["installer_bytes"]
        same_digest = (existing.get("digest") or "").lower() == digest
        if same_size and same_digest:
            print(f"资产已存在且一致，保留：{asset_name}")
        else:
            if release.get("draft") is not True:
                raise SystemExit(f"{tag} 已发布，资产不一致或缺少摘要，禁止替换。修复请升级补丁版本")
            if not args.replace_asset:
                raise SystemExit(
                    f"已有资产 {asset_name} 与本地不一致（size {existing.get('size')} vs {info['installer_bytes']}, "
                    f"digest {existing.get('digest')}）；如需替换请加 --replace-asset"
                )
            print(f"删除旧资产并重新上传：{asset_name}")
            api("DELETE", f"{base}/releases/assets/{existing['id']}", token)
            need_upload = True
    if need_upload:
        raw = INSTALLER.read_bytes()
        upload_url = f"https://uploads.github.com/repos/{REPO}/releases/{release_id}/assets?name={asset_name}"
        status, uploaded = api("POST", upload_url, token, raw=raw,
                               content_type="application/octet-stream; charset=utf-8", timeout=600)
        print(f"已上传：{asset_name}，size={uploaded.get('size')}，state={uploaded.get('state')}")

    status, final = api("GET", f"{base}/releases/tags/{tag}", token)
    asset = next((a for a in final.get("assets") or [] if a.get("name") == asset_name), None)
    print(f"Release: {final.get('html_url')}")
    if asset:
        print(f"Asset: {asset.get('name')} size={asset.get('size')} digest={asset.get('digest')} "
              f"download={asset.get('browser_download_url')}")
    return 0


# ---------------------------------------------------------------- ci
class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def download_job_log(job_id: int, dest: Path, token: str) -> bool:
    url = f"https://api.github.com/repos/{REPO}/actions/jobs/{job_id}/logs"
    req = urllib.request.Request(url, headers={
        "Authorization": f"Bearer {token}",
        "User-Agent": "lore-release-skill",
        "Accept": "application/vnd.github+json",
    })
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        opener.open(req, timeout=60)
        return False
    except urllib.error.HTTPError as err:
        if err.code not in (301, 302, 303, 307, 308):
            print(f"  下载日志失败 job {job_id}: HTTP {err.code}")
            return False
        location = err.headers.get("Location")
    if not location:
        return False
    try:
        with urllib.request.urlopen(urllib.request.Request(location, headers={"User-Agent": "lore-release-skill"}),
                                    timeout=120) as resp:
            data = resp.read()
    except Exception as err:  # noqa: BLE001
        print(f"  下载日志失败 job {job_id}: {err}")
        return False
    dest.parent.mkdir(parents=True, exist_ok=True)
    if data[:2] == b"PK":
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            names = sorted(zf.namelist())
            dest.write_bytes(zf.read(names[-1]))
    else:
        dest.write_bytes(data)
    return True


def find_tag_run(token: str, tag: str) -> dict:
    base = f"https://api.github.com/repos/{REPO}"
    status, data = api("GET", f"{base}/actions/workflows/{WORKFLOW}/runs?event=push&per_page=50", token)
    runs = [r for r in data.get("workflow_runs", []) if r.get("head_branch") == tag]
    if not runs:
        runs = [r for r in data.get("workflow_runs", []) if r.get("display_title", "").endswith(tag)]
    if not runs:
        raise SystemExit(f"未找到标签 {tag} 触发的 {WORKFLOW} 运行")
    runs.sort(key=lambda r: r.get("created_at") or "", reverse=True)
    return runs[0]


def print_jobs(job: dict, jobs: list) -> None:
    print(f"Run: {job.get('html_url')} id={job.get('id')}")
    print(f"  status={job.get('status')} conclusion={job.get('conclusion')} head={job.get('head_sha', '')[:10]} "
          f"event={job.get('event')} branch={job.get('head_branch')}")
    print(f"  created={job.get('created_at')} updated={job.get('updated_at')}")
    for j in jobs:
        print(f"  - [{j.get('status')}/{j.get('conclusion')}] {j.get('name')} (id={j.get('id')})")
        for s in j.get("steps") or []:
            if s.get("status") != "completed" or s.get("conclusion") in ("failure", "timed_out", "cancelled"):
                print(f"      step {s.get('number')}: {s.get('name')} -> {s.get('status')}/{s.get('conclusion')}")


def cmd_ci(args) -> int:
    if not args.run_id and not args.version:
        raise SystemExit("请提供版本号或 --run-id")
    token = github_token()
    if args.run_id:
        status, job = api("GET", f"https://api.github.com/repos/{REPO}/actions/runs/{args.run_id}", token)
    else:
        tag = f"v{normalize_version(args.version)}" if not args.version.startswith("v") else args.version
        job = find_tag_run(token, tag)
    run_id = job["id"]
    deadline = time.monotonic() + args.timeout_min * 60
    last_state = None
    while True:
        state = (job.get("status"), job.get("conclusion"))
        if state != last_state:
            print(f"[{datetime.now().strftime('%H:%M:%S')}] run {run_id}: status={state[0]} conclusion={state[1]}",
                  flush=True)
            last_state = state
        if job.get("status") == "completed":
            break
        if not args.wait:
            print("（尚未完成；加 --wait 可等待结束）")
            return 2
        if time.monotonic() > deadline:
            print(f"等待超时（{args.timeout_min} 分钟），run {run_id} 仍为 {job.get('status')}")
            return 2
        time.sleep(15)
        _, job = api("GET", f"https://api.github.com/repos/{REPO}/actions/runs/{run_id}", token)
    _, jobs_data = api("GET", f"https://api.github.com/repos/{REPO}/actions/runs/{run_id}/jobs?per_page=100", token)
    jobs = jobs_data.get("jobs", [])
    print_jobs(job, jobs)
    if job.get("conclusion") != "success":
        log_dir = ROOT / ".runs" / "release-logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        for j in jobs:
            if j.get("conclusion") in ("failure", "timed_out", "cancelled"):
                dest = log_dir / f"ci-{run_id}-{j['id']}.log"
                if download_job_log(j["id"], dest, token):
                    print(f"\n--- {j.get('name')} 日志末尾（{dest.relative_to(ROOT)}）---")
                    lines = read_text(dest).splitlines()
                    for line in lines[-args.tail:]:
                        print(line)
        return 1
    return 0


# ---------------------------------------------------------------- verify
def cmd_verify(args) -> int:
    ver = normalize_version(args.version)
    tag = f"v{ver}"
    token = github_token()
    checks = []

    def record(name: str, ok: bool, detail: str) -> None:
        checks.append((name, ok, detail))
        print(f"[{'OK' if ok else 'FAIL'}] {name}: {detail}")

    notes_path = NOTES_DIR / f"{tag}.md"
    notes = read_text(notes_path) if notes_path.exists() else None
    record("发布说明文件", notes is not None, str(notes_path.relative_to(ROOT)))

    local_tag = git_capture(["rev-parse", "-q", "--verify", f"refs/tags/{tag}^{{commit}}"], check=False)
    remote_tag = remote_tag_commit(tag)
    record("远端标签与本地一致", bool(local_tag) and remote_tag == local_tag,
           f"local={local_tag[:10] if local_tag else None} remote={remote_tag[:10] if remote_tag else None}")

    info = local_manifest()
    base = f"https://api.github.com/repos/{REPO}"
    status, release = api("GET", f"{base}/releases/tags/{tag}", token, soft=True)
    if status != 200 or not isinstance(release, dict):
        record("GitHub Release", False, f"HTTP {status}")
        return 1
    record("GitHub Release 存在且已发布", not release.get("draft"), f"id={release.get('id')} url={release.get('html_url')}")
    if notes is not None:
        record("发布说明与标签提交一致", notes_match_tag(notes, tag), tag)
        same_body = (release.get("body") or "").replace("\r\n", "\n").strip() == notes.replace("\r\n", "\n").strip()
        record("Release 说明与本地一致", same_body, str(notes_path.relative_to(ROOT)))
    asset = next((a for a in release.get("assets") or [] if a.get("name") == INSTALLER.name), None)
    if asset is None:
        record("Release 安装包资产", False, f"缺少 {INSTALLER.name}")
    else:
        digest = (asset.get("digest") or "").lower()
        matches = digest.startswith("sha256:") and notes_match_installer(notes or "", asset.get("size"), digest[7:])
        if info.get("installer_exists"):
            matches = (matches and asset.get("size") == info["installer_bytes"]
                       and digest == f"sha256:{info['installer_sha256'].lower()}")
        record("Release 安装包资产与校验表一致", matches,
               f"size={asset.get('size')} digest={asset.get('digest')} "
               f"url={asset.get('browser_download_url')}")

    status, data = api("GET", f"{base}/actions/workflows/{WORKFLOW}/runs?event=push&per_page=50", token, soft=True)
    if status != 200 or not isinstance(data, dict):
        record("GitHub Actions 工作流", False, f"HTTP {status}")
    else:
        runs = [r for r in data.get("workflow_runs", []) if r.get("head_branch") == tag]
        runs.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        if not runs:
            record("GitHub Actions 工作流", False, f"未找到标签 {tag} 的运行")
        else:
            run = runs[0]
            sha_ok = bool(local_tag) and run.get("head_sha") == local_tag
            ok = run.get("status") == "completed" and run.get("conclusion") == "success" and sha_ok
            record("GitHub Actions 工作流通过", ok,
                   f"run={run.get('id')} status={run.get('status')}/{run.get('conclusion')} "
                   f"sha={str(run.get('head_sha'))[:10]} test_ok={sha_ok} url={run.get('html_url')}")
            if not ok:
                _, jobs_data = api("GET", f"{base}/actions/runs/{run['id']}/jobs?per_page=100", token, soft=True)
                if isinstance(jobs_data, dict):
                    for j in jobs_data.get("jobs", []):
                        if j.get("conclusion") not in ("success", "skipped", None):
                            print(f"      失败 job: {j.get('name')} ({j.get('conclusion')})")

    failed = [name for name, ok, _ in checks if not ok]
    print("\n=== 发布核验汇总 ===")
    for name, ok, _ in checks:
        print(f"  {'OK  ' if ok else 'FAIL'} {name}")
    if failed:
        print(f"未通过：{', '.join(failed)}")
        return 1
    print(f"发布 {tag} 全部核验通过")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="release.py", description="Lore 桌面发行流程脚本")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("bump", help="统一升级 7 个版本文件")
    p.add_argument("version")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_bump)

    p = sub.add_parser("check", help="运行版本检查/后端/前端验证")
    p.add_argument("--quick", action="store_true", help="跳过后端和课程引擎全量 pytest")
    p.add_argument("--e2e", action="store_true", help="额外运行桌面端到端冒烟")
    p.add_argument("--browser", choices=["edge", "chromium"], default=None, help="e2e 浏览器（edge 使用本机 Edge）")
    p.set_defaults(func=cmd_check)

    p = sub.add_parser("build", help="打包 Windows 安装包与免安装目录")
    p.add_argument("--skip-smoke", action="store_true")
    p.add_argument("--with-windows-ci", action="store_true", help="额外运行 windows-ci.ps1（安装/便携测试）")
    p.set_defaults(func=cmd_build)

    p = sub.add_parser("manifest", help="计算安装包/免安装目录大小与 SHA-256，校验发布说明")
    p.add_argument("version", nargs="?")
    p.set_defaults(func=cmd_manifest)

    p = sub.add_parser("tag", help="创建并推送版本标签（需先提交推送 main）")
    p.add_argument("version")
    p.add_argument("--move", action="store_true", help="仅修正本次尚未发布的标签")
    p.add_argument("--allow-dirty", action="store_true")
    p.add_argument("--allow-not-main", action="store_true")
    p.set_defaults(func=cmd_tag)

    p = sub.add_parser("publish", help="创建/更新 GitHub Release 并上传安装包")
    p.add_argument("version")
    p.add_argument("--notes-file", default=None)
    p.add_argument("--replace-asset", action="store_true", help="仅允许替换未发布草稿中的资产")
    p.add_argument("--dry-run", action="store_true")
    p.set_defaults(func=cmd_publish)

    p = sub.add_parser("ci", help="查看/等待标签触发的 CI 运行并打印失败日志")
    p.add_argument("version", nargs="?", help="版本（如 2.1.0/v2.1.0）；与 --run-id 二选一")
    p.add_argument("--run-id", type=int, default=None)
    p.add_argument("--wait", action="store_true")
    p.add_argument("--timeout-min", type=int, default=45)
    p.add_argument("--tail", type=int, default=80)
    p.set_defaults(func=cmd_ci)

    p = sub.add_parser("verify", help="核验 Release、资产摘要、标签与标签 CI 结果")
    p.add_argument("version")
    p.set_defaults(func=cmd_verify)
    return parser


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
