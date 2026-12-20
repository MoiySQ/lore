"""Atomically move a local course into a recoverable archive."""
from __future__ import annotations

import json
import logging
import os
import shutil
import time
from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException

from . import config, course_jobs, curriculum_store as cs, learning_activity, storage, workspace_ctx
from .common import optional_workspace
from .exporter import export_root_for
from .scope import account_id, scoped

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api", tags=["course archive"])


@contextmanager
def _bound_workspace(raw: str | None):
    """Archive operations share the same workspace binding as course CRUD."""
    if raw is None or not str(raw).strip():
        yield workspace_ctx.active()
        return
    try:
        target = optional_workspace(raw)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    with workspace_ctx.bind(target):
        yield target


def _root() -> Path:
    return scoped(config.DATA_DIR) / "course-archive"


def _cleanup_entry(directory: Path) -> None:
    try:
        if not directory.is_dir() or (directory / "course").exists():
            return
        (directory / "course.json").unlink(missing_ok=True)
        if not any(directory.iterdir()):
            directory.rmdir()
    except OSError:
        logger.warning("Could not clean up course archive entry %s", directory, exc_info=True)


def _invalidate_exports(slug: str) -> None:
    for key in (slug, "_home"):
        (export_root_for(key) / ".stamp").unlink(missing_ok=True)


def _retry_file_operation(operation: Callable[[], None]) -> None:
    for delay in (0.05, 0.1, 0.2, 0.4):
        try:
            operation()
            return
        except OSError as exc:
            if getattr(exc, "winerror", None) not in (5, 32, 33):
                raise
            time.sleep(delay)
    operation()


def _active_job_for(db, slug: str) -> bool:
    job = course_jobs.latest(db, account_id.get())
    return bool(job and job["status"] in course_jobs.ACTIVE and course_jobs.target_slug(job) == slug)


def _course_summary(slug: str) -> dict:
    subject = cs.get_subject(slug) if cs.is_valid_slug(slug) else None
    if subject is None:
        raise HTTPException(404, "找不到课程。")
    drafts = submissions = reviews = 0
    if (scoped(config.DATA_DIR) / "learning-activity.sqlite3").is_file():
        with learning_activity.database() as db:
            drafts = db.execute("SELECT COUNT(*) FROM drafts WHERE slug=? AND value<>''", (slug,)).fetchone()[0]
            submissions = db.execute("SELECT COUNT(*) FROM submissions WHERE slug=?", (slug,)).fetchone()[0]
            reviews = db.execute("SELECT COUNT(*) FROM practice_reviews WHERE slug=?", (slug,)).fetchone()[0]
    return {"slug": slug, "name": subject["name"], "drafts": drafts, "submissions": submissions, "reviews": reviews,
            "sessions": sum(session.get("subject_slug") == slug for session in storage.list_sessions())}


@router.get("/courses/{slug}/archive-preview")
def preview(slug: str, workspace: str | None = None):
    with _bound_workspace(workspace):
        return _course_summary(slug)


@router.post("/courses/{slug}/archive")
def archive(slug: str, workspace: str | None = None) -> dict:
    with _bound_workspace(workspace):
        info = _course_summary(slug)
        with course_jobs.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if _active_job_for(db, slug):
                raise HTTPException(409, "请先停止此课程的生成任务。")
            source = cs.subject_dir(slug)
            if source.is_symlink() or source.is_junction():
                raise HTTPException(422, "无法移走链接指向的课程目录。")
            identifier = str(uuid4())
            destination = _root() / identifier
            try:
                destination.mkdir(parents=True, exist_ok=False)
            except OSError as exc:
                raise HTTPException(409, "暂时无法创建课程归档，请稍后重试。") from exc
            try:
                info.update(
                    id=identifier,
                    archived_at=datetime.now(timezone.utc).isoformat(),
                    workspace=str(cs.workspace_dir()),
                )
                (destination / "course.json").write_text(json.dumps(info, ensure_ascii=False), encoding="utf-8")
                _retry_file_operation(lambda: _invalidate_exports(slug))
                _retry_file_operation(lambda: os.rename(source, destination / "course"))
            except OSError as exc:
                _cleanup_entry(destination)
                logger.info("Could not archive course %s: %s", slug, exc)
                raise HTTPException(409, "课程目录暂时无法移走，请关闭占用文件的程序后重试。") from exc
        return {"ok": True, "archive_id": identifier}


def _entry(directory: Path) -> dict | None:
    data_path = directory / "course"
    if (not data_path.is_dir() or directory.is_symlink() or directory.is_junction()
            or data_path.is_symlink() or data_path.is_junction()):
        return None
    try:
        info = json.loads((directory / "course.json").read_text(encoding="utf-8"))
        if (not isinstance(info, dict) or info.get("id") != str(UUID(directory.name))
                or not all(isinstance(info.get(key), str) for key in ("slug", "name", "archived_at"))
                or not cs.is_valid_slug(info["slug"])):
            return None
        return info
    except (OSError, ValueError):
        return None


@router.get("/course-archive")
def list_archived(workspace: str | None = None):
    with _bound_workspace(workspace):
        current = str(cs.workspace_dir())
        items = [
            info for directory in _root().glob("*")
            if (info := _entry(directory))
            and (not info.get("workspace") or info["workspace"] == current)
        ]
        return {"items": sorted(items, key=lambda info: info["archived_at"], reverse=True)}


@router.post("/course-archive/{identifier}/restore")
def restore(identifier: UUID, workspace: str | None = None):
    with _bound_workspace(workspace):
        directory = _root() / str(identifier)
        info = _entry(directory)
        if not info:
            raise HTTPException(404, "找不到这门已移走的课程。")
        if info.get("workspace") and info["workspace"] != str(cs.workspace_dir()):
            raise HTTPException(404, "找不到这门已移走的课程。")
        slug = info["slug"]
        target = cs.subject_dir(slug)
        with course_jobs.database() as db:
            db.execute("BEGIN IMMEDIATE")
            if target.exists() or _active_job_for(db, slug):
                raise HTTPException(409, "同一课程标识已存在，请先处理当前课程。")
            try:
                target.parent.mkdir(parents=True, exist_ok=True)
                _retry_file_operation(lambda: _invalidate_exports(slug))
                _retry_file_operation(lambda: os.rename(directory / "course", target))
            except OSError as exc:
                raise HTTPException(409, "课程目录暂时无法恢复，请稍后重试。") from exc
            _cleanup_entry(directory)
        return {"ok": True, "slug": slug}


def delete(slug: str, archived: Path | None = None) -> dict:
    if archived is None:
        _course_summary(slug)
    source = archived / "course" if archived else cs.subject_dir(slug)
    if source.is_symlink() or source.is_junction():
        raise HTTPException(422, "无法删除链接指向的课程目录。")
    pending = (source.parent if archived else source.parent.parent) / f".deleted-{uuid4()}"
    activity_path = scoped(config.DATA_DIR) / "learning-activity.sqlite3"
    has_activity = activity_path.is_file()
    moved = False
    try:
        if has_activity and archived:
            # Archives written by earlier versions can predate some activity tables.
            with learning_activity.database():
                pass
        with course_jobs.database() as jobs:
            if has_activity:
                jobs.execute("ATTACH DATABASE ? AS activity", (str(activity_path),))
            jobs.execute("BEGIN IMMEDIATE")
            if _active_job_for(jobs, slug):
                raise HTTPException(409, "请先停止此课程的生成任务。")
            if archived and cs.get_subject(slug) is not None:
                raise HTTPException(409, "有同一标识的在学课程，请先处理在学课程。")
            _retry_file_operation(lambda: _invalidate_exports(slug))
            _retry_file_operation(lambda: os.rename(source, pending))
            moved = True
            jobs.execute(
                """DELETE FROM course_job_requests WHERE uid=? AND job_id IN
                   (SELECT id FROM course_jobs WHERE uid=? AND
                    (slug=? OR (COALESCE(slug, '')='' AND 'course-' || REPLACE(id, '-', '')=?)))""",
                (account_id.get(), account_id.get(), slug, slug),
            )
            jobs.execute(
                """DELETE FROM course_jobs WHERE uid=? AND
                   (slug=? OR (COALESCE(slug, '')='' AND 'course-' || REPLACE(id, '-', '')=?))""",
                (account_id.get(), slug, slug),
            )
            if has_activity:
                jobs.execute("""DELETE FROM activity.practice_review_additions WHERE review_id IN
                                (SELECT id FROM activity.practice_reviews WHERE slug=?)""", (slug,))
                for table in ("positions", "reading_bookmarks", "drafts", "submissions", "practice_reviews"):
                    jobs.execute(f"DELETE FROM activity.{table} WHERE slug=?", (slug,))
    except OSError as exc:
        if moved:
            _retry_file_operation(lambda: os.rename(pending, source))
        raise HTTPException(409, "暂时无法删除课程，请稍后重试。") from exc
    except Exception:
        if moved:
            _retry_file_operation(lambda: os.rename(pending, source))
        raise
    try:
        _retry_file_operation(lambda: shutil.rmtree(pending))
    except OSError:
        logger.warning("Could not remove deleted course files %s", pending, exc_info=True)
        raise HTTPException(500, "课程已从课程库移除，但部分本地文件未能清除。") from None
    finally:
        if archived:
            _cleanup_entry(archived)
    return {"ok": True}


@router.delete("/course-archive/{identifier}")
def delete_archived(identifier: UUID, workspace: str | None = None):
    with _bound_workspace(workspace):
        directory = _root() / str(identifier)
        info = _entry(directory)
        if not info or (info.get("workspace") and info["workspace"] != str(cs.workspace_dir())):
            raise HTTPException(404, "找不到归档课程。")
        return delete(info["slug"], directory)


def is_archived(slug: str) -> bool:
    return any(info["slug"] == slug for directory in _root().glob("*/course.json")
               if (info := _entry(directory.parent)))


def orphaned_metadata(archive_root: Path) -> list[Path]:
    """List residual metadata for manual review without touching archived courses."""
    return sorted(
        metadata for metadata in archive_root.glob("*/course.json")
        if metadata.is_file() and not metadata.is_symlink() and not metadata.parent.is_symlink()
        and not metadata.parent.is_junction() and not (metadata.parent / "course").exists()
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description="列出课程归档中缺少课程目录的元数据")
    parser.add_argument("archive_root", type=Path, help="需要检查的 course-archive 目录")
    args = parser.parse_args()
    for metadata in orphaned_metadata(args.archive_root):
        print(metadata)
