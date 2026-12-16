"""课程图谱与进度路由。"""
from __future__ import annotations

from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from .. import course_jobs, course_progress, course_research, curriculum_store as cs, learning_overview, produce
from .. import workspace_ctx
from ..scope import account_id
from ..common import optional_workspace, require_subject
from ..models import (
    CreateSubjectRequest,
    PatchSubjectRequest,
    SaveCurriculumRequest,
    UpdateProgressRequest,
)

router = APIRouter(prefix="/api", tags=["courses"])


@contextmanager
def bound_workspace(raw: str | None) -> Iterator[Path | None]:
    """把可选的 ?workspace= query 挂进会话级上下文：没给走全局发现；
    给了但目录不存在 422。yield 的是绑定后的路径（可能为 None）。"""
    with workspace_ctx.bind(optional_workspace(raw)) as bound:
        yield bound


def _effective_views(curriculum: dict, entries: dict) -> list[dict[str, Any]]:
    nodes = curriculum.get("nodes") or []
    return [
        cs.effective_node(node, entries.get(node.get("id")), i + 1, cs.TRANSITIONS)
        for i, node in enumerate(nodes)
        if isinstance(node, dict)
    ]


@router.get("/courses")
def list_courses(workspace: str | None = None) -> list[dict[str, Any]]:
    with bound_workspace(workspace):
        unpublished = course_jobs.unpublished_slugs()
        return [course for course in cs.list_subjects() if course["slug"] not in unpublished]


@router.post("/courses")
def create_course(payload: CreateSubjectRequest, workspace: str | None = None) -> dict[str, Any]:
    if account_id.get():
        raise HTTPException(403, "请通过 AI 开课创建课程")
    with bound_workspace(workspace):
        name = payload.name.strip()
        if not name:
            raise HTTPException(422, "科目名称不能为空")
        if payload.slug is not None and not cs.is_valid_slug(payload.slug):
            raise HTTPException(422, "slug 格式非法：只允许小写字母、数字，用连字符分隔")
        summary = cs.create_subject(name, payload.slug, (payload.goal or "").strip())
        if summary is None:
            if payload.slug:
                raise HTTPException(409, f"slug 已存在：{payload.slug}")
            raise HTTPException(409, "自动生成的 slug 冲突，请显式指定 slug")
        return summary


@router.get("/courses/{slug}")
def get_course(slug: str, workspace: str | None = None, current: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        subject = require_subject(slug)
        research = course_research.load(cs.subject_dir(slug))
        curriculum = cs.get_curriculum(slug) or {}
        entries = cs.get_progress(slug).get("nodes") or {}
        nodes = _effective_views(curriculum, entries)
        if account_id.get():
            base = cs.subject_dir(slug)
            unpublished = slug in course_jobs.unpublished_slugs()
            pending = course_jobs.unpublished_nodes(slug)
            for node in nodes:
                page = produce.existing_lesson_page(base, node["index"], node["id"])
                node["published"] = not unpublished and node["id"] not in pending and produce.lesson_availability(
                    base, int(page.name.partition("-")[0]), node["id"], node["kind"],
                )["state"] == "ready"
        edges = [
            {"from": edge.get("from"), "to": edge.get("to"), "reason": edge.get("reason") or ""}
            for edge in (curriculum.get("edges") or [])
            if isinstance(edge, dict)
        ]
        return {
            "subject": {
                "name": subject.get("name", ""),
                "slug": subject.get("slug") or slug,
                "goal": subject.get("goal", ""),
                "created_at": subject.get("created_at", ""),
                "status": subject.get("status", ""),
            },
            "graph": {"nodes": nodes, "edges": edges},
            "recommendation": learning_overview.recommend(slug, current, snapshot=(curriculum, entries)),
            "research": research.model_dump(mode="json", exclude={"sources": {"__all__": {"snippet"}}}) if research else None,
        }


@router.get("/courses/{slug}/recommendation")
def get_recommendation(slug: str, current: str, workspace: str | None = None) -> dict:
    with bound_workspace(workspace):
        require_subject(slug)
        return learning_overview.recommend(slug, current)


@router.put("/courses/{slug}/curriculum")
def save_curriculum(slug: str, payload: SaveCurriculumRequest, workspace: str | None = None) -> Any:
    with bound_workspace(workspace):
        require_subject(slug)
        data = {"nodes": payload.nodes, "edges": payload.edges}
        problems = cs.validate_curriculum(data)
        if problems:
            return JSONResponse(
                status_code=422,
                content={"detail": "课程数据校验失败", "problems": problems},
            )
        cs.save_curriculum(slug, data)
        return {"ok": True}


@router.patch("/courses/{slug}")
def patch_course(slug: str, payload: PatchSubjectRequest, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        if payload.status is not None and payload.status not in cs.SUBJECT_STATUSES:
            raise HTTPException(422, f"科目状态非法：{payload.status}")
        if payload.name is not None and not payload.name.strip():
            raise HTTPException(422, "科目名称不能为空")
        name = payload.name.strip() if payload.name is not None else None
        summary = cs.update_subject(slug, name=name, goal=payload.goal, status=payload.status)
        if summary is None:
            raise HTTPException(404, f"科目不存在：{slug}")
        return summary


@router.delete("/courses/{slug}")
def delete_course(slug: str, workspace: str | None = None) -> dict[str, Any]:
    def remove():
        require_subject(slug)
        if not cs.delete_subject(slug):
            raise HTTPException(404, f"科目不存在：{slug}")
        return {"ok": True}

    with bound_workspace(workspace):
        if not account_id.get():
            return remove()
        from ..course_archive import delete

        return delete(slug)


@router.put("/courses/{slug}/nodes/{node_id}/progress")
def update_node_progress(
    slug: str,
    node_id: str,
    payload: UpdateProgressRequest,
    workspace: str | None = None,
) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        return course_progress.update_progress(slug, node_id, payload)


@router.post("/courses/{slug}/nodes/{node_id}/start-learning")
def start_learning(
    slug: str,
    node_id: str,
    workspace: str | None = None,
) -> dict[str, Any]:
    """打开课件即「开始学习」：未开始 → 学习中（上游 advance「开始学习」事件口径）。

    幂等：已在学习中或已学完的节点原样返回，保持进度文件不变。
    """
    with bound_workspace(workspace):
        require_subject(slug)
        curriculum = cs.get_curriculum(slug) or {}
        nodes = [node for node in (curriculum.get("nodes") or []) if isinstance(node, dict)]
        node = next((item for item in nodes if item.get("id") == node_id), None)
        if node is None:
            raise HTTPException(404, f"节点不存在：{node_id}")

        index = next(i for i, item in enumerate(nodes, 1) if item is node)
        changed = False
        with cs.progress_transaction(slug) as progress:
            entries = progress.setdefault("nodes", {})
            entry = dict(entries.get(node_id) or {})
            if cs.normalize_status(entry.get("status") or node.get("status") or "未开始") == "未开始":
                entry["status"] = "学习中"
                entries[node_id] = entry
                changed = True

        return {"ok": True, "changed": changed, "node": cs.effective_node(node, entry, index, cs.TRANSITIONS)}
