"""Single-user desktop runtime."""
from __future__ import annotations

import hashlib
import hmac
import os
import re
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException
from starlette.staticfiles import StaticFiles

from contextlib import asynccontextmanager

from . import config, course_archive, course_jobs, curriculum_store, learning_activity, webdav_sync
from .router_registry import register_learning_routes
from .routers import uploads
from .scope import account_id, scoped

DESKTOP_TOKEN = os.getenv("LORE_DESKTOP_TOKEN", "")


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


class DesktopUI(StaticFiles):
    """Serve only the exported Next.js tree, including extensionless page URLs."""

    def get_path(self, scope):
        path = super().get_path(scope)
        if path == ".":
            return "index.html"
        return path if Path(path).suffix else path + ".html"

    async def get_response(self, path, scope):
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = (
            "private, max-age=31536000, immutable"
            if scope["path"].startswith("/_next/static/") else "no-cache"
        )
        return response


class DesktopScope:
    def __init__(self, app, ui_dir=None):
        self.app = app
        self.ui = DesktopUI(directory=ui_dir) if ui_dir else None

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        request = Request(scope)
        if DESKTOP_TOKEN and not hmac.compare_digest(
            request.headers.get("x-lore-desktop", "").encode(), DESKTOP_TOKEN.encode()
        ):
            return await JSONResponse({"detail": "请从 Lore 桌面应用打开。"}, 403)(scope, receive, send)
        path, method = scope["path"], scope["method"]
        if self.ui and path != "/api" and not path.startswith("/api/"):
            try:
                return await self.ui(scope, receive, send)
            except HTTPException as exc:
                return await JSONResponse({"detail": exc.detail}, exc.status_code)(scope, receive, send)
        uid = "local"
        exclusive = (path == webdav_sync.SYNC_PATH
                     or method == "DELETE" and re.fullmatch(r"/api/courses/[^/]+/?", path) is not None
                     or method == "POST" and path.startswith("/api/course-archive/"))
        if not webdav_sync.begin(uid, exclusive):
            return await JSONResponse({"detail": "学习数据正在使用，请稍后重试。"}, 409)(scope, receive, send)
        token = account_id.set(uid)
        try:
            await self.app(scope, receive, send)
        finally:
            account_id.reset(token)
            webdav_sync.end(uid, exclusive)


@asynccontextmanager
async def lifespan(app: FastAPI):
    webdav_sync.recover_interrupted()
    token = account_id.set("local")
    try:
        config.ensure_dirs()
        config.load_settings()
        curriculum_store.ensure_workspace()
        uploads.cleanup_pending()
    finally:
        account_id.reset(token)
    async with course_jobs.lifespan(app):
        yield


app = FastAPI(title="Lore Desktop", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)
app.add_middleware(DesktopScope, ui_dir=os.getenv("LORE_STATIC_DIR"))
app.include_router(course_jobs.router)
app.include_router(course_archive.router)
app.include_router(learning_activity.router)
app.include_router(webdav_sync.router)


@app.get("/api/health")
def health():
    return {"status": "ok", "engine": "lore", "shared": True, "desktop": True}


@app.get("/api/runtime")
def runtime():
    token = account_id.set("local")
    try:
        config.ensure_dirs()
        curriculum_store.ensure_workspace()
        setup_completed = config.load_settings().get("ai_setup_completed", False)
    finally:
        account_id.reset(token)
    return {"shared": True, "desktop": True, "name": "本机学习空间",
            "ai_setup_completed": setup_completed}


@app.get("/api/runtime/revision")
def revision(request: Request):
    sessions = scoped(config.SESSIONS_DIR)
    marks = []
    subjects = curriculum_store.subjects_dir()
    paths = list(sessions.glob("*.json"))
    for name in ("subject.yaml", "course-facts.json", "progress.yaml"):
        paths.extend(subjects.glob(f"*/{name}"))
    for path in paths:
        if path.name.startswith(".") or path.is_symlink():
            continue
        try:
            info = path.stat()
        except FileNotFoundError:
            continue
        marks.append((str(path), info.st_mtime_ns, info.st_size))
    try:
        activity = (scoped(config.DATA_DIR) / "learning-activity.sqlite3").stat().st_mtime_ns
    except FileNotFoundError:
        activity = 0
    return {"revision": digest(str(sorted(marks))), "learning_revision": str(activity),
            "name": "本机学习空间"}


register_learning_routes(app)


async def exports(scope, receive, send):
    target = scope["path"].removeprefix(scope.get("root_path", "")).strip("/").split("/", 1)[0]
    if target not in {"", "_home"} and (
        not curriculum_store.is_valid_slug(target) or curriculum_store.get_subject(target) is None
    ):
        return await JSONResponse({"detail": "找不到课程。"}, 404)(scope, receive, send)
    directory = scoped(config.DATA_DIR) / "exports"
    directory.mkdir(parents=True, exist_ok=True)
    await StaticFiles(directory=directory, html=True)(scope, receive, send)


app.mount("/api/exports", app=exports)
