"""Account-scoped reading positions and versioned practice records."""
from __future__ import annotations

import hashlib
import json
import sqlite3
import time
from contextlib import closing, contextmanager
from datetime import date, timedelta
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError

from . import concurrency, config, curriculum_store as cs, produce
from .common import require_node
from .learning_contract import CHECKPOINT_ANCHOR, checkpoint_for, criteria_lines, valid_question
from .models import GradeRequest
from .review_schedule import next_review
from .quiz_bank import find_quiz_file, items_at
from .services.grading import grade_attempt
from .scope import account_id, scoped

router = APIRouter(prefix="/api", tags=["learning activity"])


@contextmanager
def database():
    path = scoped(config.DATA_DIR) / "learning-activity.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=5)) as db, db:
        db.row_factory = sqlite3.Row
        db.executescript("""
            CREATE TABLE IF NOT EXISTS positions (
                slug TEXT PRIMARY KEY, node TEXT NOT NULL, touched REAL NOT NULL
            );
            CREATE TABLE IF NOT EXISTS reading_bookmarks (
                slug TEXT NOT NULL, node TEXT NOT NULL, version TEXT NOT NULL,
                heading TEXT NOT NULL, section TEXT NOT NULL, offset REAL NOT NULL,
                PRIMARY KEY (slug, node)
            );
            CREATE TABLE IF NOT EXISTS drafts (
                slug TEXT, node TEXT, content TEXT, question TEXT,
                revision INTEGER NOT NULL, value TEXT NOT NULL,
                PRIMARY KEY (slug,node,content,question)
            );
            CREATE TABLE IF NOT EXISTS submissions (
                operation TEXT PRIMARY KEY, slug TEXT, node TEXT, content TEXT, question TEXT,
                answer TEXT NOT NULL, feedback TEXT
            );
            CREATE TABLE IF NOT EXISTS practice_reviews (
                id TEXT PRIMARY KEY, slug TEXT NOT NULL, node TEXT NOT NULL,
                content TEXT NOT NULL, question TEXT NOT NULL, prompt TEXT NOT NULL,
                mistake TEXT NOT NULL, explanation TEXT NOT NULL, due_on TEXT,
                stage INTEGER NOT NULL DEFAULT 0, closed INTEGER NOT NULL DEFAULT 0,
                UNIQUE (slug,node,content,question)
            );
            CREATE TABLE IF NOT EXISTS practice_review_additions (
                operation TEXT PRIMARY KEY, review_id TEXT NOT NULL
            );
            CREATE INDEX IF NOT EXISTS practice_reviews_due ON practice_reviews(due_on, closed);
            CREATE INDEX IF NOT EXISTS submissions_by_lesson ON submissions(slug,node,content);
        """)
        yield db


def positions() -> dict:
    if not account_id.get() or not (scoped(config.DATA_DIR) / "learning-activity.sqlite3").exists():
        return {}
    with database() as db:
        return {row["slug"]: (row["node"], row["touched"]) for row in db.execute("SELECT * FROM positions")}


def saved(db, key):
    row = db.execute(
        "SELECT revision,value FROM drafts WHERE slug=? AND node=? AND content=? AND question=?", key
    ).fetchone()
    return dict(row) if row else {"value": "", "revision": 0}


def record(row, item: dict | None = None):
    return {"operation": row["operation"], "answer": json.loads(row["answer"]),
            "feedback": json.loads(row["feedback"]) if row["feedback"] else None,
            **_reference_material(item)}


def bank(slug, node_id, *, curriculum: dict | None = None):
    node, index = require_node(slug, node_id, curriculum=curriculum)
    base = cs.subject_dir(slug)
    quiz = find_quiz_file(base, node_id, index)
    items = items_at(quiz) if quiz else []
    page = base / produce.lesson_rel(index, node_id, "md")
    if not quiz and page.is_file():
        raise HTTPException(409, "题库缺失，请重新准备课件。")
    content = hashlib.sha256(json.dumps(items, ensure_ascii=False, sort_keys=True).encode())
    try:
        content.update(page.read_bytes())
    except FileNotFoundError:
        if items:
            raise HTTPException(409, "本课讲解尚未生成。") from None
    if checkpoint_for(node):
        try:
            content.update((base / produce.lab_rel(index)).read_bytes())
        except FileNotFoundError:
            pass
    return content.hexdigest(), {item["id"]: item for item in items}


def require_checkpoint_submission(slug: str, node_id: str, operation: UUID | None, checked: list[int]) -> None:
    if operation is None:
        raise HTTPException(409, "请先提交本课的独立验收，对照达标证据后再完成课时。")
    version, items = bank(slug, node_id)
    with database() as db:
        row = db.execute(
            "SELECT question, rowid FROM submissions WHERE operation=? AND slug=? AND node=? AND content=?",
            (str(operation), slug, node_id, version),
        ).fetchone()
        if row is not None and db.execute(
            "SELECT 1 FROM submissions WHERE slug=? AND node=? AND content=? AND question=? AND rowid>?",
            (slug, node_id, version, row["question"], row["rowid"]),
        ).fetchone():
            row = None
    item = items.get(row["question"]) if row else None
    if not item or item.get("anchor") != CHECKPOINT_ANCHOR or not valid_question(item):
        raise HTTPException(409, "请提交当前版本的独立验收，并使用最近一次作答自查。")
    criteria = criteria_lines(item["criteria"])
    if sorted(set(checked)) != list(range(len(criteria))):
        raise HTTPException(422, "请逐项核对独立验收的达标证据。")


def cached_bank(banks: dict, slug: str, node_id: str, outlines: dict) -> tuple:
    key = slug, node_id
    if key not in banks:
        try:
            banks[key] = (bank(slug, node_id, curriculum=outlines[slug])
                          if slug in outlines else bank(slug, node_id))
        except HTTPException:
            banks[key] = ("", {})
    return banks[key]


def pending_practice(slugs: set[str], *, banks: dict | None = None, outlines: dict | None = None) -> dict:
    if not slugs or not account_id.get() or not (scoped(config.DATA_DIR) / "learning-activity.sqlite3").exists():
        return {}
    with database() as db:
        rows = db.execute(
            "SELECT slug,node,content,question FROM drafts WHERE TRIM(value)<>'' ORDER BY rowid DESC"
        ).fetchall()
    result = {}
    banks = {} if banks is None else banks
    outlines = outlines or {}
    for slug, node, version, question in rows:
        if slug not in slugs or slug in result:
            continue
        actual, items = cached_bank(banks, slug, node, outlines)
        if version == actual and question in items:
            result[slug] = {"node": node, "version": version, "question": question}
    return result


class ReadingBookmark(BaseModel):
    version: str = Field(min_length=1, max_length=128)
    heading: str = Field(max_length=240)
    section: str = Field(max_length=80)
    offset: float = Field(ge=0, le=1)


@router.get("/courses/{slug}/nodes/{node_id}/reading-position")
def get_reading_position(slug: str, node_id: str):
    require_node(slug, node_id)
    with database() as db:
        row = db.execute(
            "SELECT version,heading,section,offset FROM reading_bookmarks WHERE slug=? AND node=?", (slug, node_id)
        ).fetchone()
    return dict(row) if row else None


@router.put("/courses/{slug}/nodes/{node_id}/reading-position")
def reading_position(slug: str, node_id: str, bookmark: ReadingBookmark | None = None):
    require_node(slug, node_id)
    with database() as db:
        db.execute("INSERT OR REPLACE INTO positions VALUES (?,?,?)", (slug, node_id, time.time()))
        if bookmark is not None:
            db.execute("INSERT OR REPLACE INTO reading_bookmarks VALUES (?,?,?,?,?,?)",
                       (slug, node_id, bookmark.version, bookmark.heading, bookmark.section, bookmark.offset))
    return {"ok": True}


@router.get("/courses/{slug}/nodes/{node_id}/practice-state")
def practice_state(slug: str, node_id: str):
    version, items = bank(slug, node_id)
    lesson = slug, node_id, version
    node, index = require_node(slug, node_id)
    checkpoint = checkpoint_for(node)
    progress = (cs.get_progress(slug).get("nodes") or {}).get(node_id) or {}
    lab_task = ""
    if checkpoint:
        try:
            lab_task = (cs.subject_dir(slug) / produce.lab_rel(index)).read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            pass
    with database() as db:
        rows = db.execute(
            "SELECT * FROM submissions WHERE slug=? AND node=? AND content=? ORDER BY rowid", lesson
        )
        results = {}
        for row in rows:
            results[row["question"]] = record(row, items.get(row["question"]))
        drafts = {question: {"value": "", "revision": 0} for question in items}
        if drafts:
            for row in db.execute(
                "SELECT question,revision,value FROM drafts WHERE slug=? AND node=? AND content=?", lesson
            ):
                if row["question"] in drafts:
                    drafts[row["question"]] = {"value": row["value"], "revision": row["revision"]}
        history = [
            {"kind": "draft", "question": row["question"], "value": row["value"]}
            for row in db.execute(
                """SELECT question,value FROM drafts WHERE slug=? AND node=? AND content!=?
                   AND value<>'' ORDER BY rowid DESC LIMIT 20""", lesson
            )
        ]
        history.extend(
            {"kind": "submission", "question": row["question"], "value": json.loads(row["answer"]),
             "feedback": json.loads(row["feedback"]) if row["feedback"] else None}
            for row in db.execute(
                """SELECT question,answer,feedback FROM submissions WHERE slug=? AND node=? AND content!=?
                   ORDER BY rowid DESC LIMIT 20""", lesson
            )
        )
    return {"version": version, "history": history, "drafts": drafts, "results": results,
            "lesson": {"title": node.get("title") or node_id, "objective": node.get("objective") or "",
                       "availability": produce.lesson_availability(cs.subject_dir(slug), index, node_id, node.get("kind") or "概念"),
                       "completed": cs.normalize_status(progress.get("status") or node.get("status")) == "已学完"},
            "checkpoint": {"task": checkpoint.task, "evidence": checkpoint.evidence, "lab_task": lab_task} if checkpoint else None,
            "items": [
                {**_public_question(item), "checkpoint": True}
                if checkpoint and item.get("anchor") == CHECKPOINT_ANCHOR else _public_question(item)
                for item in sorted(items.values(), key=lambda item: item.get("anchor") == CHECKPOINT_ANCHOR)
            ]}


def _question_kind(item: dict) -> str:
    if (item.get("anchor") != CHECKPOINT_ANCHOR and item.get("opts")
            and (item.get("tier") or item.get("kind") in ("单选题", "选择题"))):
        return "客观题"
    if (item.get("anchor") != CHECKPOINT_ANCHOR and not item.get("opts")
            and isinstance(item.get("expected_output"), str) and item["expected_output"].strip()):
        return "运行结果"
    return item.get("kind") or ("客观题" if item.get("opts") else "开放题")


def _public_question(item: dict) -> dict:
    kind = _question_kind(item)
    fields = ("id", "anchor", "q", "opts") if kind == "客观题" else ("id", "anchor", "q")
    fields += ("tier", "hint")
    if kind == "运行结果" and isinstance(item.get("sample_code"), str):
        fields += ("sample_code",)
    return {"kind": kind, **{key: item[key] for key in fields if key in item}}


def _reference_material(item: dict | None) -> dict:
    if not item or _question_kind(item) != "开放题":
        return {}
    answer, criteria = item.get("answer"), item.get("criteria")
    return {"reference": {"answer": str(answer or ""), "criteria": str(criteria or "")}} if answer or criteria else {}


class PredictionAnswer(BaseModel):
    kind: Literal["prediction"]
    prediction: str = Field(max_length=4000)
    observation: str = Field(max_length=4000)
    comparison: str = Field(max_length=4000)
    locked: bool


def _prediction(value: str) -> PredictionAnswer | None:
    try:
        return PredictionAnswer.model_validate_json(value)
    except ValidationError:
        return None


def _validate_prediction_draft(value: str, previous: str) -> None:
    prior = _prediction(previous)
    updated = _prediction(value)
    if prior and prior.locked:
        if not updated or not updated.locked or updated.prediction != prior.prediction:
            raise HTTPException(409, "预测已经锁定。完成本次验证后可重新作答。")
        return
    if not value:
        return
    if updated is None:
        raise HTTPException(422, "预测草稿的格式有误。")
    if updated.observation.strip() or updated.comparison.strip():
        raise HTTPException(422, "请先单独保存并锁定预测。")
    if updated.locked and not updated.prediction.strip():
        raise HTTPException(422, "请先填写预测。")


def _prediction_feedback(item: dict, answer: str, draft: str) -> dict:
    attempt = _prediction(answer)
    locked = _prediction(draft)
    if not attempt or not locked or not attempt.locked or not locked.locked or attempt.prediction != locked.prediction:
        raise HTTPException(422, "请先保存并锁定预测，再提交验证。")
    if not all(text.strip() for text in (attempt.prediction, attempt.observation, attempt.comparison)):
        raise HTTPException(422, "请填写预测、实测结果和比对说明。")
    return {"kind": "prediction", "prediction_guide": str(item.get("预测") or ""),
            "comparison_guide": str(item.get("比对") or "")}


class DraftInput(BaseModel):
    question: str = Field(max_length=10000)
    version: str = Field(min_length=64, max_length=64)
    expected_revision: int = Field(ge=0)
    value: str = Field(max_length=20000)


class SubmissionInput(DraftInput):
    operation: UUID
    assisted: bool = False


def question_for(slug, node, version, question):
    actual, items = bank(slug, node)
    if actual != version:
        raise HTTPException(409, "题库已更新。旧版本的草稿和作答仍保存在账号中。")
    if question not in items:
        raise HTTPException(404, "找不到这道题。")
    return items[question]


@router.put("/courses/{slug}/nodes/{node_id}/practice-draft")
def put_draft(slug: str, node_id: str, payload: DraftInput):
    item = question_for(slug, node_id, payload.version, payload.question)
    key = slug, node_id, payload.version, payload.question
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = saved(db, key)
        if current["revision"] != payload.expected_revision and current["value"] != payload.value:
            return {"conflict": True, **current}
        if current["value"] == payload.value:
            return {"conflict": False, **current}
        if _question_kind(item) == "预测验证":
            _validate_prediction_draft(payload.value, current["value"])
        revision = current["revision"] + 1
        db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?,?,?)", (*key, revision, payload.value))
    return {"conflict": False, "revision": revision, "value": payload.value}


@router.put("/courses/{slug}/nodes/{node_id}/practice-submission")
def submit(slug: str, node_id: str, payload: SubmissionInput):
    return _submit(slug, node_id, payload, inline=False)


def _submit(slug: str, node_id: str, payload: SubmissionInput, *, inline: bool):
    operation = str(payload.operation)
    key = slug, node_id, payload.version, payload.question
    if not payload.value.strip():
        raise HTTPException(422, "请先作答。")
    item = question_for(slug, node_id, payload.version, payload.question)
    kind = _question_kind(item)
    if inline and (item["anchor"] == CHECKPOINT_ANCHOR or kind not in ("客观题", "运行结果")):
        raise HTTPException(422, "此题请在答题卡中提交。")
    answer = payload.value if kind == "运行结果" else payload.value.strip()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        prior = db.execute("SELECT * FROM submissions WHERE operation=?", (operation,)).fetchone()
        if prior:
            if tuple(prior[field] for field in ("slug","node","content","question")) != key or json.loads(prior["answer"]) != answer:
                raise HTTPException(409, "此提交编号已用于另一次作答。")
            return {"conflict": False, "result": record(prior, item), "draft": saved(db, key)}
        current = saved(db, key)
        if not inline and current["revision"] != payload.expected_revision:
            return {"conflict": True, "draft": current}
        feedback = None
        if kind == "运行结果":
            from .course_templates import compare_result
            expected = item["expected_output"]
            feedback = {"correct": compare_result(answer, expected, item.get("answer_policy", "exact_result"),
                                                    item.get("tolerance")), "expected_output": expected,
                        "explanation": item.get("why")}
        elif kind == "预测验证":
            feedback = _prediction_feedback(item, answer, current["value"])
        elif kind == "客观题":
            options = item.get("opts") or []
            if not answer.isascii() or not answer.isdecimal() or len(answer) > 4 or int(answer) >= len(options):
                raise HTTPException(422, "请选择一个有效选项。")
            if type(item.get("ans")) is not int or not 0 <= item["ans"] < len(item["opts"]):
                raise HTTPException(422, "题库的正确选项无效。")
            feedback = {"correct": int(answer) == item["ans"], "option": item["ans"], "explanation": item.get("why")}
        if feedback and payload.assisted:
            feedback["assisted"] = True
        db.execute("INSERT INTO submissions VALUES (?,?,?,?,?,?,?)",
                   (operation, *key, json.dumps(answer), json.dumps(feedback, ensure_ascii=False) if feedback else None))
        advance_review(db, key, feedback, operation)
        cleared = current
        if not inline:
            cleared = {"revision": current["revision"] + 1, "value": ""}
            db.execute("INSERT OR REPLACE INTO drafts VALUES (?,?,?,?,?,?)", (*key, cleared["revision"], ""))
    return {"conflict": False, "result": {"operation": operation, "answer": answer, "feedback": feedback,
                                         **_reference_material(item)}, "draft": cleared}


def lesson_signal(slug: str, node_id: str, version: str, items: dict) -> dict:
    """Only current-version, objectively checked exercises can guide the pace."""
    attempts = {}
    with database() as db:
        for row in db.execute(
            "SELECT question,feedback FROM submissions WHERE slug=? AND node=? AND content=? "
            "AND feedback IS NOT NULL ORDER BY rowid", (slug, node_id, version)
        ):
            q = row["question"]
            item = items.get(q)
            if not item or item["anchor"] == CHECKPOINT_ANCHOR or _question_kind(item) not in ("客观题", "运行结果"):
                continue
            feedback = json.loads(row["feedback"])
            correct = _known_result(feedback)
            if correct is None:
                continue
            state = attempts.setdefault(q, {"first": correct and not feedback.get("assisted"), "tries": 0})
            state["tries"] += 1
            state["correct"] = correct
    weak = [q for q, result in attempts.items() if not result["correct"]]
    independent = sum(bool(result["first"]) for result in attempts.values())
    mode = ("review" if weak else "challenge" if independent >= 2 else
            "apply" if attempts else "start")
    return {"mode": mode, "attempts": attempts, "weak": weak, "independent": independent}


@router.put("/courses/{slug}/nodes/{node_id}/inline-submission")
def submit_inline(slug: str, node_id: str, payload: SubmissionInput, workspace: str | None = None):
    from .routers.courses import bound_workspace
    with bound_workspace(workspace):
        result = _submit(slug, node_id, payload, inline=True)
        version, items = bank(slug, node_id)
        return {"feedback": result["result"]["feedback"], "signal": lesson_signal(slug, node_id, version, items)}


@router.post("/courses/{slug}/nodes/{node_id}/practice-feedback/{operation}")
async def feedback(slug: str, node_id: str, operation: UUID):
    operation_id = str(operation)
    key = f"practice-feedback:{account_id.get()}:{operation_id}"
    try:
        owner = concurrency.acquire(key, "另一端正在获取这次作答的反馈，稍后会自动同步。")
    except concurrency.ConflictError as exc:
        raise HTTPException(409, str(exc)) from None
    try:
        with database() as db:
            row = db.execute("SELECT * FROM submissions WHERE operation=? AND slug=? AND node=?",
                             (operation_id, slug, node_id)).fetchone()
        if not row:
            raise HTTPException(404, "找不到已保存的作答。")
        if row["feedback"]:
            return record(row)
        item = question_for(slug, node_id, row["content"], row["question"])
        if _question_kind(item) != "开放题":
            raise HTTPException(422, "此题型使用随题反馈。")
        answer = json.loads(row["answer"])
        result = await grade_attempt(GradeRequest(
            question=item["q"], criteria=item.get("criteria") or "", answer=answer, reference_answer=item.get("answer")
        ), strict=True)
        with database() as db:
            db.execute("UPDATE submissions SET feedback=? WHERE operation=?",
                       (json.dumps(result, ensure_ascii=False), operation_id))
            advance_review(db, (slug, node_id, row["content"], row["question"]), result, operation_id)
            return record(db.execute("SELECT * FROM submissions WHERE operation=?", (operation_id,)).fetchone(), item)
    finally:
        concurrency.release_if_owner(key, owner)


class PredictionReviewInput(BaseModel):
    matched: bool


@router.put("/courses/{slug}/nodes/{node_id}/practice-prediction-review/{operation}")
def prediction_review(slug: str, node_id: str, operation: UUID, payload: PredictionReviewInput):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM submissions WHERE operation=? AND slug=? AND node=?",
                         (str(operation), slug, node_id)).fetchone()
        if row is None:
            raise HTTPException(404, "找不到这次作答。")
        submission = record(row)
        feedback = submission["feedback"]
        if not feedback or feedback.get("kind") != "prediction":
            raise HTTPException(422, "这次作答没有待自评的预测验证。")
        question_for(slug, node_id, row["content"], row["question"])
        if "matched" in feedback:
            if feedback["matched"] != payload.matched:
                raise HTTPException(409, "这次自评已保存。可重新作答后再次自评。")
            return submission
        feedback["matched"] = payload.matched
        db.execute("UPDATE submissions SET feedback=? WHERE operation=?",
                   (json.dumps(feedback, ensure_ascii=False), str(operation)))
        advance_review(db, (slug, node_id, row["content"], row["question"]), feedback, str(operation))
        return submission


def _known_result(feedback: dict | None) -> bool | None:
    if not feedback or feedback.get("needs_review"):
        return None
    if isinstance(feedback.get("correct"), bool):
        return feedback["correct"]
    if feedback.get("kind") == "prediction" and isinstance(feedback.get("matched"), bool):
        return feedback["matched"]
    verdict = feedback.get("verdict")
    return verdict == "通过" if verdict in {"通过", "部分通过", "不通过"} else None


def advance_review(db, key, feedback: dict | None, operation: str) -> None:
    correct = _known_result(feedback)
    if correct is None:
        return
    latest = db.execute(
        """SELECT operation FROM submissions
           WHERE slug=? AND node=? AND content=? AND question=? ORDER BY rowid DESC LIMIT 1""", key
    ).fetchone()
    if latest is None or latest["operation"] != operation:
        return
    row = db.execute(
        "SELECT stage, due_on FROM practice_reviews WHERE slug=? AND node=? AND content=? AND question=? AND closed=0",
        key,
    ).fetchone()
    if not row:
        return
    schedule = next_review(row["stage"], row["due_on"], correct, date.today())
    if schedule is None:
        return
    stage, due = schedule
    db.execute("UPDATE practice_reviews SET stage=?, due_on=? WHERE slug=? AND node=? AND content=? AND question=?",
               (stage, due, *key))


def _review_rows(*, due_only: bool = False, banks: dict | None = None, outlines: dict | None = None) -> list[dict]:
    if not account_id.get() or not (scoped(config.DATA_DIR) / "learning-activity.sqlite3").exists():
        return []
    where = "WHERE closed=0 AND due_on<=?" if due_only else ""
    params = (date.today().isoformat(),) if due_only else ()
    with database() as db:
        rows = db.execute(f"SELECT * FROM practice_reviews {where} ORDER BY due_on IS NULL, due_on, rowid DESC", params)
        cards = [dict(row) for row in rows]
    banks = {} if banks is None else banks
    outlines = outlines or {}
    for card in cards:
        version, items = cached_bank(banks, card["slug"], card["node"], outlines)
        card["stale"] = version != card["content"] or card["question"] not in items
    return cards


def due_reviews(slugs: set[str], *, banks: dict | None = None, outlines: dict | None = None) -> list[dict]:
    if not slugs:
        return []
    return [card for card in _review_rows(due_only=True, banks=banks, outlines=outlines) if not card["stale"] and card["slug"] in slugs]


@router.get("/practice-reviews")
def get_practice_reviews():
    return {"items": _review_rows()}


@router.put("/courses/{slug}/nodes/{node_id}/practice-review/{operation}")
def save_practice_review(slug: str, node_id: str, operation: UUID):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM submissions WHERE operation=? AND slug=? AND node=?",
                         (str(operation), slug, node_id)).fetchone()
        if row is None:
            raise HTTPException(404, "找不到这次作答。")
        key = slug, node_id, row["content"], row["question"]
        feedback = record(row)["feedback"]
        if _known_result(feedback) is not False:
            raise HTTPException(422, "请先完成判分并确认这道题需要复习。")
        existing = db.execute(
            "SELECT id, closed, due_on FROM practice_reviews WHERE slug=? AND node=? AND content=? AND question=?", key,
        ).fetchone()
        if existing is not None and (existing["id"] == str(operation) or db.execute(
            "SELECT 1 FROM practice_review_additions WHERE operation=?", (str(operation),)
        ).fetchone()):
            return _review_status(existing)
        item = question_for(*key)
        mistake = json.loads(row["answer"])
        if _question_kind(item) == "客观题" and item.get("opts") and mistake.isdecimal() and int(mistake) < len(item["opts"]):
            mistake = item["opts"][int(mistake)]
        elif feedback.get("kind") == "prediction" and (prediction := _prediction(mistake)):
            mistake = f"预测：{prediction.prediction}\n实测：{prediction.observation}\n比对：{prediction.comparison}"
        explanation = (feedback.get("explanation") or feedback.get("comparison_guide")
                       or "；".join(feedback.get("missing") or []) or feedback.get("comment") or "回看本课评分要点。")
        due = (date.today() + timedelta(days=1)).isoformat()
        review_id = existing["id"] if existing is not None else str(operation)
        if existing is None:
            db.execute(
                "INSERT INTO practice_reviews (id,slug,node,content,question,prompt,mistake,explanation,due_on) "
                "VALUES (?,?,?,?,?,?,?,?,?)",
                (review_id, *key, item["q"], mistake, explanation, due),
            )
        else:
            db.execute(
                """UPDATE practice_reviews SET prompt=?, mistake=?, explanation=?, due_on=?, stage=0, closed=0
                   WHERE id=?""", (item["q"], mistake, explanation, due, review_id),
            )
        db.execute("INSERT INTO practice_review_additions VALUES (?,?)", (str(operation), review_id))
        return _review_status({"id": review_id, "closed": 0, "due_on": due})


def _review_status(row):
    return {"id": row["id"], "closed": bool(row["closed"]), "due_on": row["due_on"]}


@router.patch("/practice-reviews/{review_id}")
def update_practice_review(review_id: UUID, action: Literal["postpone", "close", "reopen"]):
    tomorrow = (date.today() + timedelta(days=1)).isoformat()
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT closed, due_on FROM practice_reviews WHERE id=?", (str(review_id),)).fetchone()
        if row is None:
            raise HTTPException(404, "找不到复习条目。")
        if action == "postpone" and not row["closed"] and row["due_on"]:
            db.execute("UPDATE practice_reviews SET due_on=? WHERE id=?", (max(tomorrow, row["due_on"]), str(review_id)))
        elif action == "close":
            db.execute("UPDATE practice_reviews SET closed=1 WHERE id=?", (str(review_id),))
        elif action == "reopen" and (row["closed"] or not row["due_on"]):
            db.execute("UPDATE practice_reviews SET closed=0, stage=0, due_on=? WHERE id=?", (tomorrow, str(review_id)))
    return {"ok": True}
