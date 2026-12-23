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
from typing import Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, HTTPException, Response
from pydantic import BaseModel, Field

from . import concurrency, config, curriculum_store as cs, errors, llm, model_calling, runtime_log, workspace_ctx
from . import course_compiler, course_estimate, course_facts, course_pipeline, course_runtime
from .common import require_provider
from .course_planning import LearningIntent, PlanningCancelled, plan_learning_course
from .device_context import teaching_context
from .llm import is_fixture_mode, request_observer
from .models import ActiveRef
from .scope import account_id, account_workspace

router = APIRouter(prefix="/api/course-jobs", tags=["course jobs"])
logger = logging.getLogger(__name__)
WAITING = "等待准备课程"
ACTIVE = {"queued", "running", "cancelling"}
JOB_STATUSES = {"queued", "running", "cancelling", "failed", "cancelled", "ready"}
STATUS_TRANSITIONS = {
    "queued": {"running", "cancelled"},
    "running": {"cancelling", "failed", "cancelled", "ready"},
    "cancelling": {"cancelled"},
    "failed": {"queued"},
    "cancelled": {"queued"},
    "ready": set(),
}


def validate_status_transition(current: str, target: str) -> bool:
    return current in JOB_STATUSES and target in JOB_STATUSES and (
        current == target or target in STATUS_TRANSITIONS[current]
    )


def require_status_transition(current: str, target: str) -> None:
    if not validate_status_transition(current, target):
        raise ValueError(f"非法课程任务状态转换：{current} → {target}")


def completed_lesson_prefix(nodes: list[dict[str, Any]], completed: int, verified) -> int:
    """Return the longest verified prefix, stopping at the first invalid lesson."""
    prefix = 0
    for index, node in enumerate(nodes[:max(0, completed)], 1):
        if not verified(index, node):
            break
        prefix = index
    return prefix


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
    return config.DATA_DIR / "course-jobs-v2.sqlite3"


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
                last_attempt REAL,
                status TEXT NOT NULL, stage TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
                slug TEXT, node_id TEXT, model_ref TEXT, retry_model_ref TEXT,
                web_search INTEGER NOT NULL DEFAULT 0, milestone INTEGER NOT NULL DEFAULT 0,
                all_lessons INTEGER NOT NULL DEFAULT 0, completed_lessons INTEGER NOT NULL DEFAULT 0,
                depth TEXT NOT NULL DEFAULT '自动', contract TEXT, metrics TEXT NOT NULL DEFAULT '{}',
                regenerate INTEGER NOT NULL DEFAULT 0, budget_usd REAL, ticket TEXT, content_checkpoint TEXT,
            phase TEXT NOT NULL DEFAULT '', attempt INTEGER NOT NULL DEFAULT 0,
            fallback_model TEXT NOT NULL DEFAULT '', resume_from TEXT NOT NULL DEFAULT '',
            lesson_filter TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (uid, id)
            );
            CREATE TABLE IF NOT EXISTS course_job_requests (
                uid TEXT NOT NULL, request_id TEXT NOT NULL, job_id TEXT NOT NULL,
                PRIMARY KEY (uid, request_id)
            );
        """)
        definitions = {
            "slug": "TEXT",
            "node_id": "TEXT",
            "ticket": "TEXT",
            "content_checkpoint": "TEXT",
            "model_ref": "TEXT",
            "retry_model_ref": "TEXT",
            "web_search": "INTEGER NOT NULL DEFAULT 0",
            "milestone": "INTEGER NOT NULL DEFAULT 0",
            "all_lessons": "INTEGER NOT NULL DEFAULT 0",
            "completed_lessons": "INTEGER NOT NULL DEFAULT 0",
            "depth": "TEXT NOT NULL DEFAULT '自动'",
            "contract": "TEXT",
            "metrics": "TEXT NOT NULL DEFAULT '{}'",
            "regenerate": "INTEGER NOT NULL DEFAULT 0",
            "budget_usd": "REAL",
            "phase": "TEXT NOT NULL DEFAULT ''",
            "attempt": "INTEGER NOT NULL DEFAULT 0",
            "fallback_model": "TEXT NOT NULL DEFAULT ''",
            "resume_from": "TEXT NOT NULL DEFAULT ''",
            "lesson_filter": "TEXT NOT NULL DEFAULT ''",
            "last_attempt": "REAL",
        }
        columns = {column[1] for column in db.execute("PRAGMA table_info(course_jobs)")}
        for name, definition in definitions.items():
            if name not in columns:
                db.execute(f'ALTER TABLE course_jobs ADD COLUMN "{name}" {definition}')
        db.execute("CREATE INDEX IF NOT EXISTS course_jobs_lesson ON course_jobs(uid, slug, node_id, created)")
        db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS course_jobs_active ON course_jobs(uid)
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
        snapshot = job_snapshot(slug, [row])
    subject, nodes, progress, design, verified = snapshot
    course = None
    started = False
    try:
        target_filter = json.loads(row["lesson_filter"]) if row["lesson_filter"] else []
    except (TypeError, ValueError):
        target_filter = []
    target = (
        next((node for node in nodes if node["id"] == row["node_id"]), None)
        if row["node_id"] else next(
            (node for node in nodes if node["id"] in target_filter),
            nodes[0] if nodes else None,
        )
    )
    if subject and target:
        course = {
            "name": subject["name"],
            "lessons": [node["title"] for node in nodes],
            "purpose": subject.get("goal", ""),
            **design,
            "outline": [{key: node.get(key) for key in ("id", "title", "objective", "kind", "problem", "practice",
                                                        "prerequisites", "teaches", "requires", "checkpoint")}
                        for node in nodes],
            "target": {"slug": slug, "id": target["id"], "title": target["title"], "workspace": None},
        }
        if row["status"] == "ready":
            entry = progress.get(target["id"]) or {}
            started = cs.normalize_status(entry.get("status") or "未开始") != "未开始"
    status, stage, error = row["status"], row["stage"], row["error"]
    try:
        lesson_filter = json.loads(row["lesson_filter"]) if row["lesson_filter"] else []
    except (TypeError, ValueError):
        lesson_filter = []
    expected_count = len(lesson_filter) if isinstance(lesson_filter, list) and lesson_filter else len(nodes)
    verified_for_job = (
        {node_id for node_id in lesson_filter if node_id in verified}
        if isinstance(lesson_filter, list) and lesson_filter
        else verified
    )
    if status == "ready" and (
        not target
        or target["id"] not in verified_for_job
        or row["all_lessons"] and len(verified_for_job) != expected_count
    ):
        status, stage, error = "failed", "课件需要重新核验", "发布清单与当前课件不一致，请重新准备。"
    if status in {"failed", "cancelled"}:
        error = errors.sanitize_course_job_error(error)
    try:
        checkpoint = json.loads(row["content_checkpoint"]) if row["content_checkpoint"] else None
    except (TypeError, ValueError):
        checkpoint = None
    checkpoint = _public_checkpoint(checkpoint, error, status)
    return {
        "id": row["id"], "status": status, "stage": stage, "error": error,
        "created_at": row["created"], "last_attempt_at": row["last_attempt"] or row["created"],
        "ready": status == "ready", "started": started, "course": course,
        "goal": row["goal"], "kind": "lesson" if row["node_id"] else "course",
        "milestone": (3 if row["node_id"] else 4) if status == "ready" else row["milestone"],
        "level": row["level"], "depth": row["depth"],
        "all_lessons": bool(row["all_lessons"]),
        "completed_lessons": row["completed_lessons"],
        "model": json.loads(model_ref) if (model_ref := row["retry_model_ref"] or row["model_ref"]) else None,
        "metrics": _public_metrics(json.loads(row["metrics"])),
        "estimate": course_estimate.estimate_for_row(row),
        "budget_usd": row["budget_usd"],
        "checkpoint": checkpoint,
        "phase": row["phase"] or (checkpoint or {}).get("phase", ""),
        "attempt": row["attempt"] or (checkpoint or {}).get("attempt", 0),
        "fallback_model": row["fallback_model"] or (checkpoint or {}).get("fallback_model", ""),
        "resume_from": row["resume_from"] or (checkpoint or {}).get("resume_from", ""),
        "lesson_filter": lesson_filter if isinstance(lesson_filter, list) else [],
    }


# 用户界面只需要进度、费用与结果概览。审校 findings、校验明细、
# 模型失败回执属于运行期诊断，只写入 runtime-logs。
_TECHNICAL_METRIC_KEYS = frozenset(
    {"last_failure", "findings", "lesson_quality", "plan_quality", "repairs", "calls"}
)


def _public_metrics(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    public = {key: value for key, value in raw.items() if key not in _TECHNICAL_METRIC_KEYS}
    calls = raw.get("calls")
    if isinstance(calls, list) and calls:
        stages = {
            "design": {"requests": 0, "seconds": 0.0, "estimated_cost_usd": 0.0, "priced": 0},
            "lessons": {"requests": 0, "seconds": 0.0, "estimated_cost_usd": 0.0, "priced": 0},
            "review": {"requests": 0, "seconds": 0.0, "estimated_cost_usd": 0.0, "priced": 0},
        }
        for call in calls:
            if not isinstance(call, dict):
                continue
            role = str(call.get("role") or "")
            stage = "design" if role in {"contract", "reverse_assess", "reverse_outline", "reverse_review"} else (
                "review" if role == "review" else "lessons")
            bucket = stages[stage]
            bucket["requests"] += 1
            bucket["seconds"] += float(call.get("ms") or 0) / 1000
            cost = call.get("estimated_cost_usd")
            if isinstance(cost, (int, float)):
                bucket["estimated_cost_usd"] += float(cost)
                bucket["priced"] += 1
        public["cost_by_stage"] = {
            name: {
                "requests": value["requests"],
                "seconds": round(value["seconds"], 1),
                "estimated_cost_usd": (round(value["estimated_cost_usd"], 6)
                                       if value["priced"] else None),
            }
            for name, value in stages.items()
        }
    return public


def _log_stats(stats: Any) -> dict[str, Any]:
    """Developer log view of generation stats; omits bulky per-call payloads."""
    if not isinstance(stats, dict):
        return {}
    return {key: value for key, value in stats.items() if key not in {"calls", "contract", "domain"}}


def _public_checkpoint(checkpoint: Any, error: str, status: str) -> Any:
    if not isinstance(checkpoint, dict) or status not in {"failed", "cancelled"}:
        return checkpoint
    value = dict(checkpoint)
    if "error" in value:
        value["error"] = error or errors.sanitize_course_job_error(value.get("error"))
    reasoning = value.get("reason")
    if reasoning and errors.looks_technical_error(reasoning):
        value.pop("reason", None)
    return value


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
        facts = course_facts.load(cs.subject_dir(slug))
        nodes = facts.curriculum(enriched=True)["nodes"] if facts else []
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
    return job if job and (row["status"] != "ready" or job["course"]) else None


@router.get("/summary")
def summary(limit: int = 20, offset: int = 0):
    """Compact cross-course task list used by the course workspace."""
    limit = max(1, min(limit, 100))
    offset = max(0, offset)
    with database() as db:
        rows = db.execute(
            """SELECT * FROM course_jobs WHERE uid=?
               ORDER BY created DESC, rowid DESC LIMIT ? OFFSET ?""",
            (account_id.get(), limit, offset),
        ).fetchall()
    jobs = [public_job(row) for row in rows]
    return {"items": jobs, "limit": limit, "offset": offset, "has_more": len(jobs) == limit}


class LessonRequest(BaseModel):
    resume_failed: bool = False
    regenerate: bool = False
    slug: str = Field(min_length=1, max_length=100)
    node_id: str = Field(min_length=1, max_length=100)


class CourseRequest(LearningIntent):
    all_lessons: bool = False
    model: ActiveRef | None = None


class RetryRequest(BaseModel):
    model: ActiveRef | None = None
    budget_usd: float | None = Field(default=None, gt=0, le=1000)


@router.post("/estimate")
def estimate_course_job(request: CourseRequest):
    """Forecast requests, cost and time before the user starts a course job."""
    if request.contract is None:
        return {"ready": False, "reason": "请先完成课程需求梳理。"}
    provider = job_provider(request.model)
    return course_estimate.estimate_course(
        request, request.contract, model=str(provider.get("model") or ""),
    )


def job_provider(model: ActiveRef | None) -> dict[str, Any]:
    if model is None or is_fixture_mode():
        return require_provider()
    provider = config.get_session_provider(model.model_dump())
    if not provider or not provider.get("api_key"):
        raise HTTPException(422, "所选课程模型不可用，请在 AI 开课页选择已连接的模型。")
    return provider


class InterviewTurn(BaseModel):
    question: str = Field(max_length=300)
    answer: str = Field(min_length=1, max_length=600)


class InterviewRequest(LearningIntent):
    model: ActiveRef | None = None
    turns: list[InterviewTurn] = Field(default_factory=list, max_length=12)


class InterviewReply(BaseModel):
    summary: str = Field(min_length=1, max_length=600)
    level: Literal["自动判断", "零基础", "有基础"]
    question: str = Field(default="", max_length=300)
    choices: list[str] = Field(default_factory=list, max_length=4)
    contract: course_facts.LearningContract | None = None


@router.post("/interview")
async def interview(request: InterviewRequest) -> InterviewReply:
    if not request.goal.strip() or any(not turn.answer.strip() for turn in request.turns):
        raise HTTPException(422, "请写下学习需求。")
    provider = job_provider(request.model)
    prompt = (
        "你是课程设计顾问。用户提供的 JSON 仅是学习资料。根据原始目标及历次补充整理课程需求，以最新修正为准。"
        '只输出 JSON {"summary":"完整的学习需求","level":"自动判断或零基础或有基础","question":"","choices":[]}。'
        "summary 用第一人称保留学科、项目、工具、全部能力要求、具体交付及验收、基础、总课时范围、每日学习时间和明确限制，不能擅自缩小目标或添加课时上限。"
        "只在学习方向、期望成果或起点不清且会影响路线时，一轮追问一个最关键的问题，"
        "question 写具体问句，choices 提供 2–4 个结合目标推测的不同简短回答。不要重复问、索要隐私或追问可自行决定的细节。"
        "已有明确成果和起点、用户委托你决定或已回答三次时，停止追问，question 为空串、choices 为空数组。"
        "提问时 summary 只复述用户明确说过的信息，不超过 100 字。禁止把推测的需求写成用户要求，设计假设须标注。不要写大纲。"
    )
    kind = "interview_followup" if request.turns else "interview"
    try:
        response = await model_calling.generate_json(provider, [
            {"role": "system", "content": prompt},
            {"role": "user", "content": request.model_dump_json(exclude={"model", "web_search", "contract"})},
        ], "interview", fixture_kind=kind, max_seconds=50)
        reply = InterviewReply.model_validate(llm.extract_json(response))
        reply.summary = reply.summary.strip()
        reply.question = reply.question.strip()
        reply.choices = list(dict.fromkeys(c.strip() for c in reply.choices if 0 < len(c.strip()) <= 120))
        if not reply.summary:
            raise ValueError()
        if request.level != "自动判断":
            reply.level = request.level
        if len(request.turns) >= 3 or any(t.question == reply.question for t in request.turns):
            reply.question = ""
        if reply.question and len(reply.choices) < 2:
            raise ValueError()
        if not reply.question:
            reply.choices = []
            reply.contract = await course_runtime.Run().call(provider, "contract", dict(
                goal=reply.summary, level=reply.level, device=teaching_context(),
                original=request.goal, turns=request.turns), course_facts.LearningContract,
                lambda value: value.validate_goal(reply.summary))
            if reply.level != "自动判断":
                reply.contract.level = reply.level
        else:
            reply.contract = None
        return reply
    except HTTPException:
        raise
    except Exception:
        raise HTTPException(502, "未能整理课程需求，请重试或切换模型。") from None


def find(db, uid: str, key: str):
    row = db.execute("SELECT * FROM course_jobs WHERE uid=? AND id=?", (uid, key)).fetchone()
    if row is None:
        raise HTTPException(404, "找不到生成任务。")
    return row


@router.get("/{job_id}")
def get_job(job_id: UUID):
    with database() as db:
        return public_job(find(db, account_id.get(), str(job_id)))


@router.get("/{job_id}/runtime-log")
def get_job_runtime_log(job_id: UUID):
    key = str(job_id)
    with database() as db:
        find(db, account_id.get(), key)
    content = runtime_log.read(key)
    if content is None:
        raise HTTPException(404, "找不到运行日志。")
    return Response(
        content=content,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="lore-course-job-{key}.log"'},
    )


def job_snapshot(slug: str, rows: list[sqlite3.Row]) -> tuple:
    subject = cs.get_subject(slug)
    base = cs.subject_dir(slug)
    try:
        facts = course_facts.load(base) if subject else None
    except (OSError, ValueError):
        facts = None
    outlines = facts.outlines() if facts else []
    nodes = facts.curriculum(enriched=True, outlines=outlines)["nodes"] if facts else []
    design = {"contract": facts.contract.model_dump(), "domain": facts.domain.model_dump(),
              **facts.plan.model_dump()} if facts else {}
    ready = [row for row in rows if row["status"] == "ready"]
    verified = set()
    if ready and nodes:
        all_lessons = any(row["all_lessons"] for row in ready)
        required = {row["node_id"] or nodes[0]["id"] for row in ready}
        filters: set[str] = set()
        for row in ready:
            try:
                values = json.loads(row["lesson_filter"]) if row["lesson_filter"] else []
            except (TypeError, ValueError):
                values = []
            if isinstance(values, list):
                filters.update(str(item) for item in values if str(item))
        verified = {
            node["id"] for i, node in enumerate(nodes, 1)
            if (node["id"] in filters if filters else (all_lessons or node["id"] in required))
            and course_compiler.verified(base, i, node["id"], facts, outlines=outlines)
        }
    return subject, nodes, (cs.get_progress(slug).get("nodes") or {}) if ready else {}, design, verified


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
    snapshot = job_snapshot(slug, rows)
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
        facts = course_facts.load(cs.subject_dir(intent.slug))
        nodes = facts.curriculum(enriched=True)["nodes"] if facts else []
        node = next((node for node in nodes if node["id"] == intent.node_id), None)
        if node is None:
            raise HTTPException(404, "找不到目标课时。")
        goal, level, slug, node_id = node["title"], "", intent.slug, intent.node_id
    else:
        goal, level = intent.goal.strip(), intent.level
        slug, node_id = None, None
        if not goal:
            raise HTTPException(422, "请选择一个方向或说说想学什么")
    web_search = isinstance(intent, LearningIntent) and intent.web_search
    all_lessons = isinstance(intent, CourseRequest) and intent.all_lessons
    model = intent.model if isinstance(intent, CourseRequest) else None
    model_ref = model.model_dump_json() if model else None
    depth = intent.depth if isinstance(intent, LearningIntent) else "自动"
    contract = course_facts.canonical(intent.contract) if isinstance(intent, LearningIntent) and intent.contract else None
    regenerate = isinstance(intent, LessonRequest) and intent.regenerate
    budget_usd = intent.budget_usd if isinstance(intent, LearningIntent) else None
    settings = (goal, level, web_search, all_lessons, model_ref, depth, contract, budget_usd)

    def matches(row: sqlite3.Row) -> bool:
        if (row["slug"], row["node_id"]) != (slug, node_id):
            return False
        if node_id is not None:
            return bool(row["regenerate"]) == regenerate
        return (
            row["goal"],
            row["level"],
            bool(row["web_search"]),
            bool(row["all_lessons"]),
            row["model_ref"],
            row["depth"],
            row["contract"],
            row["budget_usd"],
        ) == settings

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
            if previous and bool(previous["regenerate"]) == regenerate and previous["status"] in {"failed", "cancelled"}:
                queue_retry(db, uid, previous["id"])
                remember_request(db, uid, key, previous["id"])
                return public_job(find(db, uid, previous["id"]))
        if not node_id:
            job_provider(model)
        else:
            # Continue on the explicitly chosen course model, including a successful retry override.
            original = db.execute(
                """SELECT COALESCE(retry_model_ref,model_ref) FROM course_jobs
                   WHERE uid=? AND id=?""", (uid, uuid_for_slug(slug)),
            ).fetchone()
            if original:
                model_ref = original[0]
        db.execute(
            """INSERT INTO course_jobs(uid,id,goal,level,slug,node_id,created,status,stage,web_search,all_lessons,model_ref,depth,contract,regenerate,budget_usd)
               VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?,?,?,?,?)""",
            (uid, key, goal, level, slug, node_id, time.time(), WAITING, web_search, all_lessons, model_ref, depth, contract, regenerate, budget_usd),
        )
        row = find(db, uid, key)
    return public_job(row)


def enqueue_filtered_regeneration(slug: str, lesson_ids: list[str], *, reason: str = "插件增强"):
    """Queue a single resumable regeneration job for selected lesson ids.

    The normal single-active-job invariant is retained. The filter is stored
    with the job so a restart can resume the same subset without regenerating
    unaffected lessons.
    """

    uid = account_id.get()
    if not cs.is_valid_slug(slug) or not cs.get_subject(slug):
        raise HTTPException(404, "找不到课程。")
    selected = list(dict.fromkeys(item.strip() for item in lesson_ids if item.strip()))
    if not selected:
        raise HTTPException(422, "没有需要重新生成的课时。")
    key = str(uuid4())
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        active = latest(db, uid)
        if active and active["status"] in ACTIVE:
            raise HTTPException(409, "请等当前课程任务结束后再重新生成增强课时。")
        facts = course_facts.load(cs.subject_dir(slug))
        nodes = facts.curriculum(enriched=True)["nodes"] if facts else []
        known = {node["id"] for node in nodes}
        selected = [item for item in selected if item in known]
        if not selected:
            raise HTTPException(404, "受影响课时已不存在。")
        db.execute(
            """INSERT INTO course_jobs(
                uid,id,goal,level,slug,node_id,created,status,stage,
                web_search,all_lessons,model_ref,depth,contract,regenerate,budget_usd,lesson_filter
            ) VALUES (?,?,?,?,?,?,?,'queued',?,?,?,?,?,?,?, ?, ?)""",
            (
                uid, key, f"{reason}：重新生成受影响课时", "", slug, None, time.time(),
                f"{reason}：等待重新生成", False, True, None, "自动", None, True, None,
                course_facts.canonical(selected),
            ),
        )
        row = find(db, uid, key)
    wake_workers()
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
        "UPDATE course_jobs SET status='queued', stage=?, error='', last_attempt=? WHERE uid=? AND id=?",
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
            current = public_job(row)
            if current["status"] != "failed" or not current["course"]:
                return current
        active = latest(db, uid)
        if active and active["status"] in ACTIVE:
            raise HTTPException(409, "请等当前课程准备完毕后再重试。")
        if payload is not None:
            if payload.model is not None:
                job_provider(payload.model)
                db.execute("UPDATE course_jobs SET retry_model_ref=? WHERE uid=? AND id=?",
                           (payload.model.model_dump_json(), uid, key))
            if payload.budget_usd is not None:
                db.execute("UPDATE course_jobs SET budget_usd=? WHERE uid=? AND id=?",
                           (payload.budget_usd, uid, key))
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
                "UPDATE course_jobs SET status='running', stage=?, last_attempt=COALESCE(last_attempt, created) WHERE uid=? AND id=?",
                ("核查现有课件" if row["node_id"] else "分析学习目标，规划课程顺序", row["uid"], row["id"]),
            )
    return row


class JobCancelled(PlanningCancelled):
    pass


async def run(row: sqlite3.Row) -> None:
    uid, key = row["uid"], row["id"]
    slug = target_slug(row)
    token = account_id.set(uid)
    course_saved = False
    started = time.monotonic()
    tracing = os.getenv("LORE_COURSE_TRACE") == "1"
    trace_dir = config.DATA_DIR / "course-traces"

    def trace(event: str, **fields: Any) -> None:
        # 运行日志始终写入应用数据目录；界面只展示友好结论。
        runtime_log.append(key, event, elapsed_ms=round((time.monotonic() - started) * 1000), **fields)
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
          since_created_ms=max(0, round((time.time() - row["created"]) * 1000)),
          goal=row["goal"], level=row["level"], depth=row["depth"],
          model_ref=row["retry_model_ref"] or row["model_ref"],
          budget_usd=row["budget_usd"], all_lessons=bool(row["all_lessons"]),
          regenerate=bool(row["regenerate"]), resume_from=row["resume_from"] or "",
          node_id=row["node_id"] or "", lesson_filter=row["lesson_filter"] or "")
    trace_token = request_observer.set(trace) if tracing else None
    try:
        last_checkpoint: dict[str, Any] = json.loads(row["content_checkpoint"]) if row["content_checkpoint"] else {}
        if not isinstance(last_checkpoint, dict):
            last_checkpoint = {}
    except (TypeError, ValueError):
        last_checkpoint = {}

    def check_cancel() -> None:
        with database() as db:
            if find(db, uid, key)["status"] == "cancelling":
                raise JobCancelled()

    def update(stage: str, status: str = "running", error: str = "", *,
               milestone: int | None = None, checkpoint: dict[str, Any] | None = None) -> None:
        nonlocal last_checkpoint
        if checkpoint is not None:
            last_checkpoint = dict(checkpoint)
        with database() as db:
            current = db.execute(
                "SELECT status FROM course_jobs WHERE uid=? AND id=?", (uid, key)
            ).fetchone()
            if current:
                # Cancellation is a terminal request from the HTTP layer. The
                # worker may still emit one already-started progress event or
                # enter its error handler after the request changes the row to
                # ``cancelling``. Keep those late events from producing an
                # illegal ``cancelling -> running/failed`` transition. The
                # finalizer below persists the cancelled state.
                if current["status"] == "cancelling" and status != "cancelled":
                    return
                require_status_transition(current["status"], status)
            details = checkpoint or {}
            phase = str(details.get("phase") or "")
            attempt = int(details.get("attempt") or 0)
            fallback_model = str(details.get("fallback_model") or "")
            resume_from = str(details.get("resume_from") or "")
            if checkpoint is None:
                db.execute(
                    """UPDATE course_jobs SET stage=?, status=?, error=?, milestone=COALESCE(?, milestone),
                       phase=COALESCE(NULLIF(?, ''), phase),
                       attempt=CASE WHEN ? > 0 THEN ? ELSE attempt END,
                       fallback_model=COALESCE(NULLIF(?, ''), fallback_model),
                       resume_from=COALESCE(NULLIF(?, ''), resume_from)
                       WHERE uid=? AND id=? AND (status != 'cancelling' OR ? = 'cancelled')""",
                    (stage, status, error, milestone, phase, attempt, attempt, fallback_model, resume_from,
                     uid, key, status),
                )
            else:
                db.execute(
                    """UPDATE course_jobs SET stage=?, status=?, error=?, milestone=COALESCE(?, milestone),
                       content_checkpoint=?, phase=?, attempt=?, fallback_model=?, resume_from=? WHERE uid=? AND id=?
                       AND (status != 'cancelling' OR ? = 'cancelled')""",
                    (stage, status, error, milestone, course_facts.canonical(checkpoint),
                     phase, attempt, fallback_model, resume_from, uid, key, status),
                )
        trace("job_status", stage=stage, status=status, error=error or None)

    provider = None

    def selected_provider() -> dict[str, Any]:
        nonlocal provider
        if provider is None:
            binding = row["retry_model_ref"] or row["model_ref"]
            model = ActiveRef.model_validate_json(binding) if binding else None
            provider = job_provider(model)
        return provider

    def save_metrics(stats: dict[str, Any]) -> None:
        with database() as db:
            db.execute("UPDATE course_jobs SET metrics=? WHERE uid=? AND id=?",
                       (course_facts.canonical(stats), uid, key))

    selected_model_name = ""
    with suppress(Exception):
        binding = row["retry_model_ref"] or row["model_ref"]
        if binding:
            selected_model_name = ActiveRef.model_validate_json(binding).model
    meter = course_runtime.Run(
        save=save_metrics,
        check=check_cancel,
        limits={"budget_usd": row["budget_usd"]} if row["budget_usd"] else None,
        model=selected_model_name,
    )
    previous_stats = json.loads(row["metrics"])
    if previous_stats:
        meter.stats.update(previous_stats)
        meter.stats["limits"] = meter.limits
        meter.stats["resumes"] = meter.stats.get("resumes", 0) + 1
        meter.started -= previous_stats.get("seconds", 0)
        meter.unit()
    run_token = course_runtime.current.set(meter)
    try:
        async def prepare(node: dict, index: int, total: int) -> None:
            prefix = f"第 {index}/{total} 节 · {node['title']} · " if row["all_lessons"] else ""
            outline_step = 0 if row["node_id"] else 1
            node_id = node["id"]
            base = cs.subject_dir(slug)
            check_cancel()
            lease = concurrency.Lease()
            lock = concurrency.produce_key(base, node_id)
            lease.add(lock, concurrency.acquire(lock, "此课正在另一个操作中准备，请稍后重试。"))

            finished = False

            async def emit(event: dict[str, Any]) -> None:
                nonlocal finished
                name = event["event"]
                check_cancel()
                trace(name, node_id=node_id, stage=event.get("stage"), code=event.get("code"))
                if name == "done":
                    finished = True
                elif name == "lesson_section":
                    update(prefix + event["label"], checkpoint={
                        "status": "running", "phase": event.get("label"),
                        "node_id": node_id, "lesson_index": index, "total_lessons": total,
                    })
                elif name == "stage" and event.get("status") == "start":
                    label, offset = {
                        "出题": ("设计练习、结果与实操任务", 0),
                        "讲解": ("编写讲解与示例", 1),
                        "检查": ("核对能力范围、参考解和验收要求", 2),
                        "编译": ("编译并核验课件", 2),
                    }[event["stage"]]
                    update(prefix + label, milestone=outline_step + offset, checkpoint={
                        "status": "running", "phase": event["stage"],
                        "node_id": node_id, "lesson_index": index, "total_lessons": total,
                    })
                elif name == "retry":
                    update(prefix + "根据复核意见局部修订", checkpoint={
                        "status": "retrying", "phase": "review",
                        "node_id": node_id, "lesson_index": index, "total_lessons": total,
                        "reason": event.get("code", "review"),
                    })

            try:
                meter.unit()
                update(prefix + "核查现有课件", milestone=outline_step)
                await course_pipeline.design(base, slug, node_id, selected_provider(), emit,
                                             regenerate=bool(row["regenerate"]))
                check_cancel()
                if not finished or not course_compiler.verified(base, index, node_id):
                    raise HTTPException(502, prefix + "课件未通过发布清单核验，请重新准备。")
                trace("verified", node_id=node_id)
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
                intent = LearningIntent(goal=row["goal"], level=row["level"], web_search=bool(row["web_search"]),
                                        depth=row["depth"], contract=json.loads(row["contract"]) if row["contract"] else None,
                                        budget_usd=row["budget_usd"])
                plan = await plan_learning_course(
                    intent, slug=slug, check_cancel=check_cancel, update_stage=update,
                    provider=selected_provider(),
                )
                course_saved = True
                nodes = plan["curriculum"]["nodes"]
            else:
                facts = course_facts.load(cs.subject_dir(slug))
                nodes = facts.curriculum(enriched=True)["nodes"] if facts else []
            if not nodes:
                raise HTTPException(422, "未找到可用的课程大纲。")
            if row["all_lessons"]:
                try:
                    lesson_filter = json.loads(row["lesson_filter"]) if row["lesson_filter"] else []
                except (TypeError, ValueError):
                    lesson_filter = []
                lesson_filter = {
                    str(item) for item in lesson_filter
                    if isinstance(item, str) and item.strip()
                }
                selected_nodes = [
                    (index, node) for index, node in enumerate(nodes, 1)
                    if not lesson_filter or node["id"] in lesson_filter
                ]
                if lesson_filter and not selected_nodes:
                    raise HTTPException(404, "受影响课时已不存在。")
                base = cs.subject_dir(slug)
                if lesson_filter:
                    completed = min(row["completed_lessons"], len(selected_nodes))
                    while completed and not course_compiler.verified(
                        base, selected_nodes[completed - 1][0], selected_nodes[completed - 1][1]["id"]
                    ):
                        completed -= 1
                else:
                    completed = completed_lesson_prefix(
                        nodes,
                        row["completed_lessons"],
                        lambda index, node: course_compiler.verified(base, index, node["id"]),
                    )
                if completed != row["completed_lessons"]:
                    with database() as db:
                        db.execute("UPDATE course_jobs SET completed_lessons=? WHERE uid=? AND id=?",
                                   (completed, uid, key))
                for ordinal, (index, node) in enumerate(selected_nodes, 1):
                    check_cancel()
                    if ordinal <= completed:
                        continue
                    if not row["regenerate"] and course_compiler.verified(base, index, node["id"]):
                        completed = ordinal
                        with database() as db:
                            db.execute("UPDATE course_jobs SET completed_lessons=? WHERE uid=? AND id=?",
                                       (completed, uid, key))
                        continue
                    await prepare(node, index, len(nodes))
                    completed = ordinal
                    with database() as db:
                        db.execute("UPDATE course_jobs SET completed_lessons=? WHERE uid=? AND id=?", (completed, uid, key))
                total_selected = len(selected_nodes)
                update(
                    f"{'受影响课时' if lesson_filter else '全课'} {total_selected} 节已准备好",
                    "ready", checkpoint={
                        "status": "ready", "phase": "complete",
                        "lesson_index": selected_nodes[-1][0], "total_lessons": total_selected,
                        "lesson_filter": sorted(lesson_filter),
                    },
                )
            else:
                index = (next((i for i, n in enumerate(nodes, 1) if n["id"] == row["node_id"]), None)
                         if row["node_id"] else 1)
                if index is None:
                    raise HTTPException(404, "大纲已更新，原目标课时已不存在。")
                await prepare(nodes[index - 1], index, len(nodes))
                update("课件已准备好" if row["node_id"] else "第一课已准备好", "ready", checkpoint={
                    "status": "ready", "phase": "complete", "node_id": nodes[index - 1]["id"],
                    "lesson_index": index, "total_lessons": len(nodes),
                })
    except JobCancelled:
        update("已停止生成，已保存的材料可以继续使用", "cancelled")
    except (HTTPException, concurrency.ConflictError) as exc:
        code, message = errors.course_user_error(exc, course_saved=course_saved)
        runtime_log.log_exception(key, "job_failed", exc, code=code,
                                  phase=last_checkpoint.get("phase") or "job",
                                  course_saved=course_saved)
        update("课件尚未完成" if course_saved else "暂时无法开课", "failed", message,
               checkpoint={**last_checkpoint, "status": "failed",
                           "phase": last_checkpoint.get("phase") or "job",
                           "error_code": code, "error": message})
    except Exception as exc:
        logger.exception("Course job failed: %s", key)
        code, message = errors.course_user_error(exc, course_saved=course_saved)
        normalized = errors.from_exception(
            exc,
            phase="course_job",
            operation="course_generation",
            source="course_jobs",
        )
        runtime_log.log_exception(
            key, "job_failed", exc, code=code, normalized_code=normalized.code,
            normalized_summary=normalized.summary, normalized_detail=normalized.detail,
            phase=last_checkpoint.get("phase") or normalized.phase, course_saved=course_saved,
            stats=_log_stats(meter.stats),
        )
        update("课件尚未完成" if course_saved else "暂时无法开课",
               "failed", message, checkpoint={
                   **last_checkpoint, "status": "failed",
                   "phase": last_checkpoint.get("phase") or normalized.phase,
                   "error_code": code, "error": message,
               })
    finally:
        trace("finished")
        course_runtime.current.reset(run_token)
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
