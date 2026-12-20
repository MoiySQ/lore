"""Lore 静态导出动作，产物统一落 `data/exports/<slug>/`。

导出器由 Python runtime 直接生成离线 HTML。消费方一律通过 reading
入口拿到 URL，不要自行拼产物内部结构。

新鲜度：源科目目录的最大文件 mtime 对比产物 `.stamp`（导出时刻）——源没变
就直接复用旧产物（按需导出，Spike 实测全工作区 0.39s，不做后台预热）。
半成品防护与旧 export 路由同口径：先在暂存目录导完，成功后才原子替换旧产物。
"""
from __future__ import annotations

from .scope import scoped

import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from . import curriculum_store as cs
from .config import DATA_DIR
from markdown_it import MarkdownIt
from html import escape


class ExportError(RuntimeError):
    """导出失败（调用方转 HTTP 错误）。"""


def export_root_for(slug: str) -> Path:
    return scoped(DATA_DIR) / "exports" / slug


def source_mtime(subject_dir: Path) -> float:
    """科目目录里最新内容文件的 mtime（跳过 .stage 暂存）。"""
    latest = 0.0
    for path in subject_dir.rglob("*"):
        if not path.is_file() or ".stage" in path.parts:
            continue
        try:
            latest = max(latest, path.stat().st_mtime)
        except OSError:
            continue
    return latest


def is_fresh(subject_dir: Path, export_root: Path) -> bool:
    stamp = export_root / ".stamp"
    if not stamp.is_file():
        return False
    try:
        stamped = float(stamp.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    return stamped >= source_mtime(subject_dir)


def _stamp(export_root: Path) -> None:
    (export_root / ".stamp").write_text(f"{time.time()}\n", encoding="utf-8")


# 同 slug 的并发导出互斥（两个请求同时换入会互踩暂存目录）
_SWAP_LOCKS_GUARD = threading.Lock()
_SWAP_LOCKS: dict[str, threading.Lock] = {}


def _swap_lock(slug: str) -> threading.Lock:
    with _SWAP_LOCKS_GUARD:
        return _SWAP_LOCKS.setdefault(slug, threading.Lock())


def _swap_in(staging: Path, export_root: Path) -> None:
    """暂存目录 → 正式产物。Windows 上 rename 到已存在目录会炸，且被占用的旧文件
    可能让 rmtree 静默残留——先试快速 rename，撞上就清理后重试，最终兜底原地覆盖
    copytree（导出是幂等重生成，覆盖无一致性风险）。"""
    last_error: OSError | None = None
    for attempt in range(3):
        try:
            staging.rename(export_root)
            _stamp(export_root)
            return
        except OSError as exc:
            last_error = exc
            shutil.rmtree(export_root, ignore_errors=True)
            time.sleep(0.2 * (attempt + 1))
    # 兜底：旧目录被占用删不净（Windows 文件锁），直接覆盖拷入
    shutil.copytree(staging, export_root, dirs_exist_ok=True)
    _stamp(export_root)
    shutil.rmtree(staging, ignore_errors=True)


@contextmanager
def _staging(slug: str):
    staging = scoped(DATA_DIR) / "exports" / f".{slug}.tmp-{uuid.uuid4().hex[:8]}"
    if staging.exists():
        shutil.rmtree(staging, ignore_errors=True)
    staging.mkdir(parents=True, exist_ok=True)
    try:
        yield staging
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def export_subject(slug: str, *, force: bool = False) -> dict[str, Any]:
    """导出一个科目到 `data/exports/<slug>`；返回 {export_dir, entry, fresh, engine}。

    fresh=True 表示源未变、复用了现有产物（不重导）。失败抛 ExportError。
    """
    subject_dir = cs.subject_dir(slug)
    if not subject_dir.is_dir():
        raise ExportError(f"科目不存在：{slug}")
    export_root = export_root_for(slug)
    if not force and not (export_root / ".reader-bridge").exists() and is_fresh(subject_dir, export_root):
        return {
            "export_dir": str(export_root.resolve()),
            "entry": str((export_root / "index.html").resolve()),
            "fresh": True,
            "engine": "cache",
        }

    return _export_lore(slug, export_root)


def export_workspace_home(slug: str = "_home") -> dict[str, Any]:
    """全工作区导出，供 /api/home 与 /api/home/reading 使用。

    主页入口由 Lore runtime 直接生成。
    产物目录 slug 固定、不区分来源工作区：新鲜度除 .stamp 时间戳外还要
    .workspace 标记与当前绑定一致，切换工作区后强制重导，避免吃到旧区产物。
    """
    export_root = export_root_for(slug)
    workspace = cs.workspace_dir()
    if _home_fresh(export_root, workspace, slug):
        return {
            "export_dir": str(export_root.resolve()),
            "entry": str((export_root / "index.html").resolve()),
            "fresh": True,
            "engine": "cache",
        }
    with _staging(slug) as staging, _swap_lock(slug):
        _render_workspace(workspace, staging)
        _swap_in(staging, export_root)
    try:
        _home_marker(slug).write_text(f"{workspace.resolve()}\n", encoding="utf-8")
    except OSError:
        pass
    return {
        "export_dir": str(export_root.resolve()),
        "entry": str((export_root / "index.html").resolve()),
        "fresh": False,
        "engine": "lore",
    }


def _home_marker(slug: str) -> Path:
    """导出来源工作区标记（落在 exports 根，不进产物目录）。"""
    return scoped(DATA_DIR) / "exports" / f".{slug}.workspace"


def _home_fresh(export_root: Path, workspace: Path, slug: str) -> bool:
    stamp = export_root / ".stamp"
    if not stamp.is_file():
        return False
    try:
        stamped = float(stamp.read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return False
    try:
        if _home_marker(slug).read_text(encoding="utf-8").strip() != str(workspace.resolve()):
            return False
    except OSError:
        return False
    return stamped >= _workspace_mtime(workspace)


def _workspace_mtime(workspace: Path) -> float:
    """.learning 下全部内容文件的最新 mtime（全工作区导出的新鲜度源）。"""
    latest = 0.0
    learning = workspace / ".learning"
    if not learning.is_dir():
        return latest
    for path in learning.rglob("*"):
        if not path.is_file() or ".stage" in path.parts or "export" in path.parts:
            continue
        try:
            latest = max(latest, path.stat().st_mtime)
        except OSError:
            continue
    return latest


def _export_lore(slug: str, export_root: Path) -> dict[str, Any]:
    with _staging(slug) as staging, _swap_lock(slug):
        _render_workspace(cs.workspace_dir(), staging, subjects=[slug])
        _swap_in(staging, export_root)
    return {
        "export_dir": str(export_root.resolve()),
        "entry": str((export_root / "index.html").resolve()),
        "fresh": False,
        "engine": "lore",
    }


_READER_STYLE = """body{font-family:system-ui,-apple-system,Segoe UI,sans-serif;max-width:900px;margin:0 auto;padding:32px;line-height:1.7;color:#202124}nav{display:flex;gap:12px;flex-wrap:wrap;margin:0 0 24px}a{color:#1769e0}pre{padding:16px;background:#f4f6f8;border-radius:8px;overflow:auto}code{background:#f4f6f8;padding:2px 4px;border-radius:4px}.lesson{border-top:1px solid #ddd;padding-top:22px;margin-top:30px}"""


def _render_workspace(workspace: Path, output: Path, subjects: list[str] | None = None) -> None:
    """生成轻量、离线、无运行时依赖的 Lore 阅读器。"""
    output.mkdir(parents=True, exist_ok=True)
    selected = set(subjects) if subjects else None
    cards: list[tuple[str, str, str]] = []
    subject_root = workspace / ".learning" / "subjects"
    if subject_root.is_dir():
        for subject_dir in sorted(subject_root.iterdir()):
            if not subject_dir.is_dir() or (selected is not None and subject_dir.name not in selected):
                continue
            subject = cs.get_subject(subject_dir.name) or {}
            title = str(subject.get("name") or subject_dir.name)
            lesson_links: list[str] = []
            lessons = subject_dir / "lessons"
            if lessons.is_dir():
                for lesson in sorted(lessons.glob("*.md")):
                    target = output / f"{subject_dir.name}-{lesson.stem}.html"
                    body = _render_lesson(lesson)
                    target.write_text(body, encoding="utf-8")
                    lesson_links.append(f'<li><a href="{target.name}">{escape(lesson.stem)}</a></li>')
            cards.append((subject_dir.name, title, "".join(lesson_links) or "<li>暂无已发布课时</li>"))
    links = "".join(f'<li><a href="{slug}.html">{escape(title)}</a></li>' for slug, title, _ in cards)
    for slug, title, lesson_links in cards:
        (output / f"{slug}.html").write_text(
            _page(f"{title} · Lore", f"<h1>{escape(title)}</h1><nav><a href='index.html'>课程首页</a></nav><ol>{lesson_links}</ol>"),
            encoding="utf-8",
        )
    _write_text(output / "index.html", _page("Lore 课程", f"<h1>Lore 课程</h1><ol>{links or '<li>暂无课程</li>'}</ol>"))


def _render_lesson(path: Path) -> str:
    text = path.read_text(encoding="utf-8")
    try:
        import yaml
        lines = text.splitlines()
        end = next(i for i in range(1, len(lines)) if lines[i].strip() in {"---", "..."})
        meta = yaml.safe_load("\n".join(lines[1:end])) or {}
        body = "\n".join(lines[end + 1:])
    except (StopIteration, OSError, UnicodeError, ValueError):
        meta, body = {}, text
    html = MarkdownIt("commonmark", {"html": False}).render(body)
    title = escape(str(meta.get("title") or path.stem))
    goal = escape(str(meta.get("goal") or ""))
    return _page(title, f"<nav><a href='index.html'>课程首页</a></nav><h1>{title}</h1><p>{goal}</p><article class='lesson'>{html}</article>")


def _page(title: str, body: str) -> str:
    return f"<!doctype html><html lang='zh-CN'><head><meta charset='utf-8'><meta name='viewport' content='width=device-width,initial-scale=1'><title>{escape(title)}</title><style>{_READER_STYLE}</style></head><body>{body}</body></html>"


def _write_text(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")


