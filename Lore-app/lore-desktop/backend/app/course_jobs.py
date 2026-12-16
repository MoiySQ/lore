"""Persistent AI course jobs for the single-process account service."""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sqlite3
import time
from threading import Lock
from contextlib import asynccontextmanager, closing, contextmanager, suppress
from pathlib import Path
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from . import concurrency, config, curriculum_store as cs, produce, workspace_ctx
from .common import require_provider
from .course_planning import LearningIntent, plan_learning_course
from .llm import is_fixture_mode, request_observer
from .models import ActiveRef
from .scope import account_id, account_workspace

router = APIRouter(prefix="/api/course-jobs", tags=["course jobs"])
logger = logging.getLogger(__name__)
WAITING = "等待准备课程"
ACTIVE = {"queued", "running", "cancelling"}


# HTTP handlers run in a thread pool. Workers and their tasks belong to the
# lifespan event loop, so notifications cross that boundary explicitly.
_scheduler_lock = Lock()
_wakeups: list[tuple[asyncio.AbstractEventLoop, asyncio.Event]] = []
_running: dict[tuple[str, str], asyncio.Task] = {}


def wake_workers() -> None:
    with _scheduler_lock:
        for loop, wakeup in _wakeups:
            loop.call_soon_threadsafe(wakeup.set)


def interrupt_job(uid: str, key: str) -> None:
    with _scheduler_lock:
        task = _running.get((uid, key))
        if task:
            task.get_loop().call_soon_threadsafe(task.cancel)


def database_path() -> Path:
    return config.DATA_DIR / "course-jobs.sqlite3"


@contextmanager
def database():
    with closing(sqlite3.connect(database_path(), timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        yield db


def initialize() -> None:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with database() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS course_jobs (
                uid TEXT NOT NULL, id TEXT NOT NULL,
                goal TEXT NOT NULL, level TEXT NOT NULL, created REAL NOT NULL,
                status TEXT NOT NULL, stage TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (uid, id)
            );
            CREATE TABLE IF NOT EXISTS course_job_requests (
                uid TEXT NOT NULL, request_id TEXT NOT NULL, job_id TEXT NOT NULL,
                PRIMARY KEY (uid, request_id)
            );
        """)
        columns = {row["name"] for row in db.execute("PRAGMA table_info(course_jobs)")}
        for name in ("slug", "node_id", "ticket", "content_checkpoint", "model_ref", "retry_model_ref"):
            if name not in columns:
                db.execute(f"ALTER TABLE course_jobs ADD COLUMN {name} TEXT")
        if "web_search" not in columns:
            db.execute("ALTER TABLE course_jobs ADD COLUMN web_search INTEGER NOT NULL DEFAULT 0")
        if "milestone" not in columns:
            db.execute("ALTER TABLE course_jobs ADD COLUMN milestone INTEGER NOT NULL DEFAULT 0")
        if "all_lessons" not in columns:
            db.execute("ALTER TABLE course_jobs ADD COLUMN all_lessons INTEGER NOT NULL DEFAULT 0")
        if "completed_lessons" not in columns:
            db.execute("ALTER TABLE course_jobs ADD COLUMN completed_lessons INTEGER NOT NULL DEFAULT 0")
        db.execute("CREATE INDEX IF NOT EXISTS course_jobs_lesson ON course_jobs(uid, slug, node_id, created)")
        db.execute("DROP INDEX IF EXISTS course_jobs_active")
        db.execute("""CREATE UNIQUE INDEX course_jobs_active ON course_jobs(uid)
                    WHERE status IN ('queued','running','cancelling')""")
        db.execute(
            "UPDATE course_jobs SET status='queued', stage=?, error='' WHERE status='running'",
            ("恢复已保存的生成进度",),
        )
        db.execute("UPDATE course_jobs SET status='cancelled', stage='已停止生成' WHERE status='cancelling'")


def slug_for(job_id: str) -> str:
    return "course-" + UUID(job_id).hex


def target_slug(row: sqlite3.Row) -> str:
    return row["slug"] or slug_for(row["id"])


def public_job(row: sqlite3.Row, snapshot: tuple | None = None) -> dict:
    slug = target_slug(row)
    if snapshot is None:
        snapshot = job_snapshot(slug, row["status"] == "ready")
    subject, nodes, progress = snapshot
    course = None
    started = False
    target = next((node for node in nodes if node["id"] == row["node_id"]), None) if row["node_id"] else (nodes[0] if nodes else None)
    if subject and target:
        course = {
            "name": subject["name"],
            "lessons": [node["title"] for node in nodes],
            "outline": [{"id": node["id"], "title": node["title"], "objective": node.get("objective") or ""}
                        for node in nodes],
            "target": {"slug": slug, "id": target["id"], "title": target["title"], "workspace": None},
        }
        if row["status"] == "ready":
            entry = progress.get(target["id"]) or {}
            started = cs.normalize_status(entry.get("status") or "未开始") != "未开始"
    return {
        "id": row["id"], "status": row["status"], "stage": row["stage"], "error": row["error"],
        "ready": row["status"] == "ready", "started": started, "course": course,
        "goal": row["goal"], "kind": "lesson" if row["node_id"] else "course", "ticket": row["ticket"],
        "milestone": (3 if row["node_id"] else 4) if row["status"] == "ready" else row["milestone"],
        "level": row["level"],
        "all_lessons": bool(row["all_lessons"]),
        "completed_lessons": row["completed_lessons"],
        "model": json.loads(model_ref) if (model_ref := row["retry_model_ref"] or row["model_ref"]) else None,
    }


def unpublished_slugs() -> set[str]:
    if not account_id.get() or not database_path().is_file():
        return set()
    with database() as db:
        rows = db.execute(
            """SELECT id FROM course_jobs WHERE uid=? AND node_id IS NULL AND status!='ready'
               AND completed_lessons=0""",
            (account_id.get(),),
        ).fetchall()
    return {slug_for(row["id"]) for row in rows}


def unpublished_nodes(slug: str) -> set[str]:
    if not account_id.get() or not database_path().is_file():
        return set()
    with database() as db:
        rows = db.execute(
            """SELECT node_id FROM course_jobs WHERE uid=? AND slug=? AND node_id IS NOT NULL
               GROUP BY node_id HAVING MAX(status='ready')=0""",
            (account_id.get(), slug),
        ).fetchall()
        batch = db.execute(
            """SELECT completed_lessons FROM course_jobs WHERE uid=? AND id=?
               AND all_lessons=1 AND status!='ready'""",
            (account_id.get(), uuid_for_slug(slug)),
        ).fetchone()
        published = {row["node_id"] for row in db.execute(
            "SELECT node_id FROM course_jobs WHERE uid=? AND slug=? AND status='ready'",
            (account_id.get(), slug),
        )} if batch else set()
    pending = {row["node_id"] for row in rows}
    if batch:
        nodes = (cs.get_curriculum(slug) or {}).get("nodes") or []
        pending.update(node["id"] for node in nodes[batch["completed_lessons"]:] if node["id"] not in published)
    return pending


def uuid_for_slug(slug: str) -> str:
    if slug.startswith("course-") and len(slug) == 39:
        with suppress(ValueError):
            return str(UUID(slug[7:]))
    return ""


def latest(db, uid: str):
    return db.execute(
        """SELECT * FROM course_jobs WHERE uid=?
        ORDER BY (status IN ('queued','running','cancelling')) DESC, created DESC, rowid DESC LIMIT 1""", (uid,)
    ).fetchone()


@router.get("")
def current_job():
    with database() as db:
        row = latest(db, account_id.get())
    job = public_job(row) if row else None
    return job if job and (not job["ready"] or job["course"]) else None


class LessonRequest(BaseModel):
    resume_failed: bool = False
    slug: str = Field(min_length=1, max_length=100)
    node_id: str = Field(min_length=1, max_length=100)


class CourseRequest(LearningIntent):
    all_lessons: bool = False
    model: ActiveRef | None = None


class RetryRequest(BaseModel):
    model: ActiveRef


def job_provider(model: ActiveRef | None) -> dict[str, Any]:
    if model is None or is_fixture_mode():
        return require_provider()
    provider = config.get_session_provider(model.model_dump())
    if not provider or not provider.get("api_key"):
        raise HTTPException(422, "所选课程模型不可用，请在 AI 开课页选择已连接的模型。")
    return provider


def find(db, uid: str, key: str):
    row = db.execute("SELECT * FROM course_jobs WHERE uid=? AND id=?", (uid, key)).fetchone()
    if row is None:
        raise HTTPException(404, "找不到生成任务。")
    return row


@router.get("/{job_id}")
def get_job(job_id: UUID):
    with database() as db:
        return public_job(find(db, account_id.get(), str(job_id)))


def job_snapshot(slug: str, ready: bool) -> tuple:
    return (cs.get_subject(slug), (cs.get_curriculum(slug) or {}).get("nodes") or [],
            (cs.get_progress(slug).get("nodes") or {}) if ready else {})


@router.get("/history/{slug}")
def history(slug: str):
    with database() as db:
        rows = db.execute(
            """SELECT * FROM course_jobs WHERE uid=? AND
               (slug=? OR (COALESCE(slug, '')='' AND 'course-' || REPLACE(id, '-', '')=?))
               ORDER BY created DESC, rowid DESC""", (account_id.get(), slug, slug)
        ).fetchall()
    if not rows:
        return []
    snapshot = job_snapshot(slug, any(row["status"] == "ready" for row in rows))
    return [public_job(row, snapshot) for row in rows]


def latest_lesson_job(db, uid: str, slug: str, node_id: str):
    return db.execute(
        """SELECT * FROM course_jobs WHERE uid=? AND slug=? AND node_id=?
           ORDER BY created DESC, rowid DESC LIMIT 1""", (uid, slug, node_id)
    ).fetchone()


@router.put("/{job_id}", status_code=202)
def enqueue(job_id: UUID, intent: LessonRequest | CourseRequest):
    with workspace_ctx.bind(account_workspace()):
        result = _enqueue(job_id, intent)
    wake_workers()
    return result


def _enqueue(job_id: UUID, intent: LearningIntent | LessonRequest):
    uid, key = account_id.get(), str(job_id)
    if isinstance(intent, LessonRequest):
        if not cs.is_valid_slug(intent.slug) or not cs.get_subject(intent.slug):
            raise HTTPException(404, "找不到课程。")
        nodes = (cs.get_curriculum(intent.slug) or {}).get("nodes") or []
        node = next((node for node in nodes if node["id"] == intent.node_id), None)
        if node is None:
            raise HTTPException(404, "找不到目标课时。")
        goal, level, slug, node_id = node["title"], "", intent.slug, intent.node_id
    else:
        goal, level, slug, node_id = intent.goal.strip(), intent.level, None, None
        if not goal:
            raise HTTPException(422, "请选择一个方向或说说想学什么")
    web_search = isinstance(intent, LearningIntent) and intent.web_search
    all_lessons = isinstance(intent, CourseRequest) and intent.all_lessons
    model = intent.model if isinstance(intent, CourseRequest) else None
    model_ref = model.model_dump_json() if model else None
    settings = (goal, level, web_search, all_lessons, model_ref)

    def matches(row: sqlite3.Row) -> bool:
        return (row["slug"], row["node_id"]) == (slug, node_id) and (
            node_id is not None or (
                row["goal"], row["level"], bool(row["web_search"]), bool(row["all_lessons"]), row["model_ref"]
            ) == settings
        )

    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        if slug and not cs.get_subject(slug):
            raise HTTPException(404, "找不到课程。")
        row = db.execute(
            """SELECT * FROM course_jobs WHERE uid=? AND id=COALESCE(
               (SELECT job_id FROM course_job_requests WHERE uid=? AND request_id=?), ?)""",
            (uid, uid, key, key),
        ).fetchone()
        if row:
            if not matches(row):
                raise HTTPException(409, "此请求已用于另一个目标。")
            return public_job(row)
        active = latest(db, uid)
        if active and active["status"] in ACTIVE:
            if matches(active):
                remember_request(db, uid, key, active["id"])
                return public_job(active)
            raise HTTPException(409, f"正在准备「{active['goal']}」。当前目标已保留，请在该任务结束后提交。")
        if isinstance(intent, LessonRequest) and intent.resume_failed:
            previous = latest_lesson_job(db, uid, intent.slug, intent.node_id)
            if previous and previous["status"] in {"failed", "cancelled"}:
                queue_retry(db, uid, previous["id"])
                remember_request(db, uid, key, previous["id"])
                return public_job(find(db, uid, previous["id"]))
        if not node_id:
            job_provider(model)
        db.execute(
            """INSERT INTO course_jobs(uid,id,goal,level,slug,node_id,created,status,stage,web_search,all_lessons,model_ref)
               VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?)""",
            (uid, key, goal, level, slug, node_id, time.time(), WAITING, web_search, all_lessons, model_ref),
        )
        row = find(db, uid, key)
    return public_job(row)


@router.post("/{job_id}/cancel")
def cancel(job_id: UUID):
    uid, key = account_id.get(), str(job_id)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = find(db, uid, key)
        if row["status"] in {"queued", "running"}:
            status, stage = ("cancelled", "已停止生成") if row["status"] == "queued" else ("cancelling", "正在停止生成")
            db.execute("UPDATE course_jobs SET status=?, stage=? WHERE uid=? AND id=?", (status, stage, uid, key))
        result = public_job(find(db, uid, key))
    if row["status"] == "running":
        interrupt_job(uid, key)
    return result


def remember_request(db, uid: str, request_id: str, job_id: str) -> None:
    db.execute("INSERT INTO course_job_requests VALUES (?,?,?)", (uid, request_id, job_id))


def queue_retry(db, uid: str, key: str) -> None:
    db.execute(
        "UPDATE course_jobs SET status='queued', stage=?, error='', ticket=NULL, created=? WHERE uid=? AND id=?",
        (WAITING, time.time(), uid, key),
    )


@router.post("/{job_id}/retry", status_code=202)
def retry(job_id: UUID, payload: RetryRequest | None = None):
    uid, key = account_id.get(), str(job_id)
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM course_jobs WHERE uid=? AND id=?", (uid, key)).fetchone()
        if row is None:
            raise HTTPException(404, "找不到开课任务。")
        if row["status"] not in {"failed", "cancelled"}:
            return public_job(row)
        active = latest(db, uid)
        if active and active["status"] in ACTIVE:
            raise HTTPException(409, "请等当前课程准备完毕后再重试。")
        if payload is not None:
            job_provider(payload.model)
            db.execute("UPDATE course_jobs SET retry_model_ref=? WHERE uid=? AND id=?",
                       (payload.model.model_dump_json(), uid, key))
        queue_retry(db, uid, key)
        row = find(db, uid, key)
    wake_workers()
    return public_job(row)


def claim():
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM course_jobs WHERE status='queued' ORDER BY created LIMIT 1").fetchone()
        if row:
            db.execute(
                "UPDATE course_jobs SET status='running', stage=? WHERE uid=? AND id=?",
                ("核查现有课件" if row["node_id"] else "分析学习目标，规划课程顺序", row["uid"], row["id"]),
            )
    return row


class JobCancelled(Exception):
    pass


async def run(row: sqlite3.Row) -> None:
    uid, key = row["uid"], row["id"]
    slug = target_slug(row)
    token = account_id.set(uid)
    course_saved = False
    started = time.monotonic()
    tracing = os.getenv("LORE_COURSE_TRACE") == "1"
    trace_dir = config.DATA_DIR / "course-traces"
    roles_started = {}

    def trace(event: str, **fields: Any) -> None:
        if not tracing:
            return
        packet = {"event": event, "elapsed_ms": round((time.monotonic() - started) * 1000), **fields}
        try:
            trace_dir.mkdir(exist_ok=True)
            with (trace_dir / f"{key}.jsonl").open("a", encoding="utf-8") as output:
                output.write(json.dumps(packet, ensure_ascii=False) + "\n")
        except OSError:
            logger.debug("Could not write course trace", exc_info=True)

    trace("started", kind="lesson" if row["node_id"] else "course",
          since_created_ms=max(0, round((time.time() - row["created"]) * 1000)))
    trace_token = request_observer.set(trace) if tracing else None

    def check_cancel() -> None:
        with database() as db:
            if find(db, uid, key)["status"] == "cancelling":
                raise JobCancelled()

    def update(stage: str, status: str = "running", error: str = "", *, milestone: int = 0) -> None:
        with database() as db:
            db.execute(
                """UPDATE course_jobs SET stage=?, status=?, error=?, milestone=MAX(milestone, ?) WHERE uid=? AND id=?
                   AND (status != 'cancelling' OR ? = 'cancelled')""",
                (stage, status, error, milestone, uid, key, status),
            )
        trace("job_status", stage=stage, status=status)

    provider = None

    def selected_provider() -> dict[str, Any]:
        nonlocal provider
        if provider is None:
            binding = row["retry_model_ref"] or row["model_ref"]
            model = ActiveRef.model_validate_json(binding) if binding else None
            provider = job_provider(model)
        return provider

    try:
        async def prepare(node: dict, index: int, total: int, checkpoint: str | None) -> None:
            prefix = f"第 {index}/{total} 节 · {node['title']} · " if row["all_lessons"] else ""
            outline_step = 0 if row["node_id"] else 1
            node_id, kind = node["id"], node["kind"]
            base = cs.subject_dir(slug)
            check_cancel()
            lease = concurrency.Lease()
            lock = concurrency.produce_key(base, node_id)
            lease.add(lock, concurrency.acquire(lock, "此课正在另一个操作中准备，请稍后重试。"))

            finished = False
            failure = ""
            last_stream_check = 0.0

            async def emit(event: dict[str, Any]) -> None:
                nonlocal finished, failure, last_stream_check
                name = event["event"]
                role_id = event.get("role_id")
                if tracing and name == "role_start":
                    roles_started[role_id] = (time.monotonic(), None, event.get("route"))
                    trace(name, role_id=role_id, route=event.get("route"))
                elif tracing and name == "role_end" and role_id in roles_started:
                    begin, first, route = roles_started.pop(role_id)
                    trace(name, role_id=role_id, route=route, status=event.get("status"),
                          duration_ms=round((time.monotonic() - begin) * 1000),
                          first_output_ms=round((first - begin) * 1000) if first is not None else None)
                elif tracing and name in {"stage", "retry", "error"}:
                    trace(name, stage=event.get("stage"), status=event.get("status"),
                          problem_count=len(event.get("problems") or []), code=event.get("code"))
                elif tracing and name == "quality_review":
                    trace(name, codes=[finding["code"] for finding in event["findings"]])
                if name == "role_event" and event.get("type") in ("text", "reasoning"):
                    now = time.monotonic()
                    if tracing and role_id in roles_started and roles_started[role_id][1] is None:
                        begin, _, route = roles_started[role_id]
                        roles_started[role_id] = (begin, now, route)
                        trace("role_first_output", role_id=role_id, route=route)
                    if now - last_stream_check >= 0.25:
                        check_cancel()
                        last_stream_check = now
                    return
                if event["event"] == "done":
                    finished = True
                    return
                if event["event"] == "handoff":
                    with database() as db:
                        db.execute("UPDATE course_jobs SET ticket=? WHERE uid=? AND id=?",
                                   (event["ticket"].get("id") or event["ticket"].get("ticket_id"), uid, key))
                if event.get("content_checkpoint"):
                    with database() as db:
                        db.execute("UPDATE course_jobs SET content_checkpoint=? WHERE uid=? AND id=?",
                                   (event["content_checkpoint"], uid, key))
                check_cancel()
                if event["event"] == "stage" and event.get("status") == "start":
                    labels = {"讲解": "编写讲解和示例", "出题": "设计随堂练习", "检查": "检查课件内容",
                              "总控复检": "重新检查课件内容", "备用派工": "继续准备课件"}
                    if event.get("stage") in labels:
                        material_steps = {"出题": 1, "检查": 2, "总控复检": 2}
                        update(prefix + labels[event["stage"]], milestone=outline_step + material_steps.get(event["stage"], 0))
                elif event["event"] == "retry":
                    update(prefix + ("模型未交付正文，改用简化请求" if event.get("code") == "compact_delivery" else "根据检查结果修改课件"))
                elif event["event"] == "error":
                    message = event.get("message", "")
                    if event.get("code") == "role_empty":
                        failure = "模型两次未交付可用正文。已完成的材料已保留，可以切换模型后继续。"
                    elif event.get("code") == "role_timeout":
                        failure = "等待模型生成本课材料超时。已完成的材料已保留，可以继续准备。"
                    elif event.get("code") == "incomplete_role_delivery":
                        failure = "本节课的材料还未准备齐全。已完成的部分会保留。"
                    elif event.get("code") == "lesson_readability":
                        failure = "讲解仍有重复内容或过长段落。可以更换模型后继续。"
                    elif message.startswith(("节点不存在", "按大纲顺序产课", "请先")):
                        failure = message

            try:
                update(prefix + "核查现有课件", milestone=outline_step)
                if produce.lesson_availability(base, index, node_id, kind)["state"] == "ready":
                    finished, _ = await produce.render_and_check(base, node_id, index, emit)
                if not finished:
                    check_cancel()
                    options = {"resume_content": checkpoint, "use_role_tools": False}
                    await produce.run_produce(base, slug, node_id, selected_provider(), emit, **options)
                if not finished:
                    check_cancel()
                    raise HTTPException(502, prefix + (failure or "本节课未能完成检查。可以重新准备课件。"))
                check_cancel()
                if tracing:
                    try:
                        artifact_summary = produce.describe_lesson_artifacts(base, index, node_id)
                    except (OSError, ValueError):
                        trace("artifact_summary_unavailable")
                    else:
                        trace("artifact_summary", **artifact_summary)
            finally:
                lease.release()

        with workspace_ctx.bind(account_workspace()):
            check_cancel()
            course_saved = cs.get_subject(slug) is not None
            if not course_saved and uid == "local":
                from .course_archive import is_archived

                if is_archived(slug):
                    raise HTTPException(409, "这门课已归档，请恢复课程后重试。")
            if not course_saved:
                if row["node_id"]:
                    raise HTTPException(404, "课程已删除。")
                intent = LearningIntent(goal=row["goal"], level=row["level"], web_search=bool(row["web_search"]))
                plan = await plan_learning_course(
                    intent, slug=slug, check_cancel=check_cancel, update_stage=update,
                    observe=trace if tracing else None, provider=selected_provider(),
                )
                if not isinstance(plan, dict):
                    details = json.loads(plan.body).get("problems", [])
                    message = "课程路线未通过检查。"
                    if details:
                        message += " " + "；".join(details[:2])
                    raise HTTPException(422, message)
                course_saved = True
                nodes = plan["curriculum"]["nodes"]
            else:
                nodes = (cs.get_curriculum(slug) or {}).get("nodes") or []
            if not nodes:
                raise HTTPException(422, "未找到可用的课程大纲。")
            if row["all_lessons"]:
                completed = row["completed_lessons"]
                checkpoint = row["content_checkpoint"]
                for index, node in enumerate(nodes[completed:], completed + 1):
                    await prepare(node, index, len(nodes), checkpoint)
                    with database() as db:
                        db.execute(
                            """UPDATE course_jobs SET completed_lessons=?, content_checkpoint=NULL, ticket=NULL
                               WHERE uid=? AND id=?""", (index, uid, key),
                        )
                    checkpoint = None
                update(f"全课 {len(nodes)} 节已准备好", "ready")
            else:
                index = (next((i for i, n in enumerate(nodes, 1) if n["id"] == row["node_id"]), None)
                         if row["node_id"] else 1)
                if index is None:
                    raise HTTPException(404, "大纲已更新，原目标课时已不存在。")
                await prepare(nodes[index - 1], index, 1, row["content_checkpoint"])
                update("课件已准备好" if row["node_id"] else "第一课已准备好", "ready")
    except JobCancelled:
        update("已停止生成，已保存的材料可以继续使用", "cancelled")
    except (HTTPException, concurrency.ConflictError) as exc:
        message = str(exc.detail) if isinstance(exc, HTTPException) else str(exc)
        update("课件尚未完成" if course_saved else "暂时无法开课", "failed", message)
    except Exception:
        logger.exception("Course job failed: %s", key)
        update("课件尚未完成" if course_saved else "暂时无法开课",
               "failed", "准备课程时发生错误，请稍后重试。")
    finally:
        trace("finished")
        if trace_token is not None:
            request_observer.reset(trace_token)
        account_id.reset(token)
        with database() as db:
            db.execute("""UPDATE course_jobs SET status='cancelled', stage='已停止生成'
                          WHERE uid=? AND id=? AND status='cancelling'""", (uid, key))


async def worker(wakeup: asyncio.Event) -> None:
    while True:
        wakeup.clear()
        row = await asyncio.to_thread(claim)
        if row is None:
            # Startup always checks the database. Periodic recovery also covers jobs
            # written by a different process or a claim interrupted by shutdown.
            with suppress(TimeoutError):
                await asyncio.wait_for(wakeup.wait(), timeout=30)
            continue
        identity = row["uid"], row["id"]
        task = asyncio.create_task(run(row))
        with _scheduler_lock:
            _running[identity] = task
        try:
            await task
        except asyncio.CancelledError:
            if asyncio.current_task().cancelling():
                raise
        finally:
            with _scheduler_lock:
                _running.pop(identity, None)
            with database() as db:
                db.execute(
                    "UPDATE course_jobs SET status='cancelled', stage='已停止生成' "
                    "WHERE uid=? AND id=? AND status='cancelling'", identity,
                )


@asynccontextmanager
async def lifespan(_app):
    initialize()
    wakeup = asyncio.Event()
    registration = asyncio.get_running_loop(), wakeup
    with _scheduler_lock:
        _wakeups.append(registration)
    task = asyncio.create_task(worker(wakeup))
    try:
        yield
    finally:
        with _scheduler_lock:
            _wakeups.remove(registration)
        task.cancel()
        with suppress(asyncio.CancelledError):
            await task
