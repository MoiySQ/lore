"""课程图谱与进度路由。"""
from __future__ import annotations

from contextlib import contextmanager
from collections.abc import Iterator
from pathlib import Path
from typing import Any
import os
from tempfile import TemporaryDirectory

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ValidationError

from .. import concurrency, course_jobs, course_progress, course_research, curriculum_store as cs, learning_overview, produce
from .. import course_environments, course_facts, workspace_ctx, plugins
from .. import environment_runtime
from .. import course_validation_runtime
from ..scope import account_id
from ..common import optional_workspace, require_subject
from ..models import (
    CreateSubjectRequest,
    PatchSubjectRequest,
    UpdateProgressRequest,
    ProjectRunRequest,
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


@router.post("/course-upgrades")
def upgrade_courses(workspace: str | None = None) -> dict:
    from ..course_upgrade import upgrade_workspace

    with bound_workspace(workspace):
        return upgrade_workspace(cs.subjects_dir())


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
        goal = (payload.goal or "").strip() or "完成课程目标"
        facts = course_facts.CourseFacts(
            contract=course_facts.LearningContract(
                subject=name,
                level="自动规划",
                environment="待课程生成任务确定",
                deliverable=goal,
                must_have=[goal],
                acceptance=["完成课程练习", "提交可复核结果"],
                lessons=1,
            ),
            plan={
                "project": {"files": [], "interfaces": [], "formats": []},
                "capabilities": [{
                    "id": "orientation",
                    "name": "课程导览",
                    "requires": [],
                    "evidence": "能说明本课程的学习路径",
                    "transfer": "能将学习路径应用到后续课程任务",
                    "covers": [1],
                    "kind": "concept",
                    "verification": "rubric",
                }],
                "milestones": [{
                    "id": "stage.orientation",
                    "deliverable": goal,
                    "evidence": ["完成课程练习", "提交可复核结果"],
                    "variant": "更换学习材料后复述路径",
                    "lessons": [{
                        "title": "课程导览",
                        "teaches": ["orientation"],
                        "goal": "理解课程目标与学习路径",
                    }],
                }],
                "final_checks": [1],
            },
        )
        summary = cs.create_subject(name, payload.slug, goal, facts=facts)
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
        facts = course_facts.load(cs.subject_dir(slug))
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
        coherence = facts.coherence_report() if facts else None
        environments = course_environments.cards(
            cs.subject_dir(slug), slug, facts.plan.project.environments
        ) if facts else []
        from .. import course_plugins
        plugin_state = course_plugins.load(cs.subject_dir(slug))
        return {
            "subject": {
                "name": subject.get("name", ""),
                "slug": subject.get("slug") or slug,
                "goal": subject.get("goal", ""),
                "created_at": subject.get("created_at", ""),
                "status": subject.get("status", ""),
            },
            "graph": {"nodes": nodes, "edges": edges},
            "coherence": coherence,
            "environments": environments,
            "validation": course_validation_runtime.latest_summary(cs.subject_dir(slug)),
            "design": {"contract": facts.contract, "domain": facts.domain, **facts.plan.model_dump(),
                       "revision": course_facts.digest(facts)} if facts else None,
            "recommendation": learning_overview.recommend(slug, current, snapshot=(curriculum, entries)),
            "research": research.model_dump(mode="json", exclude={"sources": {"__all__": {"snippet"}}}) if research else None,
            "plugins": {
                "revision": plugin_state.revision,
                "bindings": [item.model_dump(mode="json") for item in plugin_state.bindings],
            },
        }


class ContractUpdate(BaseModel):
    revision: str
    contract: course_facts.LearningContract


@router.patch("/courses/{slug}/design/contract")
def update_contract(slug: str, payload: ContractUpdate, workspace: str | None = None) -> dict:
    with bound_workspace(workspace), course_jobs.database() as db:
        db.execute("BEGIN IMMEDIATE")
        require_subject(slug)
        base = cs.subject_dir(slug)
        latest = course_jobs.latest(db, account_id.get())
        if latest and latest["status"] in course_jobs.ACTIVE and course_jobs.target_slug(latest) == slug:
            raise HTTPException(409, "请先停止或完成正在运行的课程生成任务。")
        facts = course_facts.load(base)
        if not facts or course_facts.digest(facts) != payload.revision:
            raise HTTPException(409, "课程设计已更新，请重新读取。")
        for field in ("subject", "deliverable", "must_have", "lessons", "route", "level"):
            if getattr(facts.contract, field) != getattr(payload.contract, field):
                raise HTTPException(422, "学习方向、必须完成的成果、起点或课程跨度改变时，需要重新设计能力图。")
        try:
            revised = course_facts.CourseFacts(contract=payload.contract, plan=facts.plan,
                                               domain=facts.domain, research_hash=facts.research_hash)
        except ValidationError as exc:
            raise HTTPException(422, "修改后的学习契约与课程能力图不一致。") from exc
        invalidated = [row["id"] for row in facts.outlines()
                       if course_facts.digest(facts.scope(row["sequence"])) != course_facts.digest(revised.scope(row["sequence"]))]
        if not invalidated:
            return {"revision": course_facts.digest(facts), "invalidated": []}
        try:
            lease = concurrency.acquire_many([
                (concurrency.produce_key(base, node), "课程正在生成，请稍后修改。") for node in invalidated
            ])
        except concurrency.ConflictError as exc:
            raise HTTPException(409, str(exc)) from exc
        try:
            # The manifest gate reads each scope's hash. Unchanged scopes stay published.
            # Replace the complete facts document only after validating the new graph.
            with cs.progress_transaction(slug) as progress, TemporaryDirectory(dir=base) as temporary:
                path = Path(temporary) / course_facts.FILE
                path.write_bytes(course_facts.canonical(revised).encode())
                os.replace(path, base / course_facts.FILE)
                for node in invalidated:
                    progress.get("nodes", {}).pop(node, None)
            return {"revision": course_facts.digest(revised), "invalidated": invalidated}
        finally:
            lease.release()


@router.get("/courses/{slug}/recommendation")
def get_recommendation(slug: str, current: str, workspace: str | None = None) -> dict:
    with bound_workspace(workspace):
        require_subject(slug)
        return learning_overview.recommend(slug, current)


def _environment_spec(slug: str, environment_id: str):
    base = cs.subject_dir(slug)
    facts = course_facts.load(base)
    if facts is None:
        raise HTTPException(404, "课程设计不存在")
    spec = next((item for item in facts.plan.project.environments if item.id == environment_id), None)
    if spec is None:
        raise HTTPException(404, "课程环境不存在")
    return base, spec


@router.post("/courses/{slug}/environments/{environment_id}/provision")
def provision_environment(slug: str, environment_id: str, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        base, spec = _environment_spec(slug, environment_id)
        if not environment_runtime.plugin_allowed(spec, slug):
            raise HTTPException(409, "课程环境插件已被停用或未获授权")
        try:
            environment_runtime.provision(base, slug, spec)
        except environment_runtime.EnvironmentRuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return course_environments.environment_card(base, slug, spec)


@router.post("/courses/{slug}/environments/{environment_id}/start")
def start_environment(slug: str, environment_id: str, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        base, spec = _environment_spec(slug, environment_id)
        if spec.kind == "web_lab":
            from ..config import load_settings
            if not (load_settings().get("features") or {}).get("web_container_runtime", False):
                raise HTTPException(409, "Web 容器运行功能未开启，请先到设置中的实验功能开启")
        if not environment_runtime.plugin_allowed(spec, slug):
            raise HTTPException(409, "课程环境插件已被停用或未获授权")
        try:
            environment_runtime.start(base, slug, spec)
            environment_runtime.health(base, slug, spec)
        except environment_runtime.EnvironmentRuntimeError as exc:
            raise HTTPException(409, str(exc)) from exc
        return course_environments.environment_card(base, slug, spec)


@router.post("/courses/{slug}/environments/{environment_id}/run")
def run_environment_project(
    slug: str,
    environment_id: str,
    payload: ProjectRunRequest,
    workspace: str | None = None,
) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        base, spec = _environment_spec(slug, environment_id)
        if not environment_runtime.plugin_allowed(spec, slug):
            raise HTTPException(409, "课程环境插件已被停用或未获授权")
        entry = plugins.registry.entries.get(spec.project_plugin)
        handler = entry.handler if entry else None
        if handler is None or not getattr(handler, "run", None):
            raise HTTPException(409, "课程项目运行能力不可用")
        try:
            root = base / ".lore" / "environments" / spec.id
            return handler.run(base, root, spec, payload.command)
        except (RuntimeError, OSError) as exc:
            raise HTTPException(409, str(exc)) from exc


@router.post("/courses/{slug}/environments/{environment_id}/health")
def health_environment(slug: str, environment_id: str, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        base, spec = _environment_spec(slug, environment_id)
        environment_runtime.health(base, slug, spec)
        return course_environments.environment_card(base, slug, spec)


@router.post("/courses/{slug}/environments/{environment_id}/stop")
def stop_environment(slug: str, environment_id: str, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        base, spec = _environment_spec(slug, environment_id)
        environment_runtime.stop(base, slug, spec)
        return course_environments.environment_card(base, slug, spec)


@router.delete("/courses/{slug}/environments/{environment_id}")
def cleanup_environment(slug: str, environment_id: str, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        base, spec = _environment_spec(slug, environment_id)
        environment_runtime.cleanup(base, slug, spec)
        return course_environments.environment_card(base, slug, spec)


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
