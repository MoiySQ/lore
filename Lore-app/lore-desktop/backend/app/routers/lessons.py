"""M2 课件展示：只读服务科目目录里已有的课件产物。"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, HTMLResponse
from pydantic import BaseModel, Field

from .. import course_compiler, course_environments, course_facts, course_jobs, curriculum_store as cs, glossary, learning_activity, produce
from ..common import require_node, require_subject
from ..learning_contract import CHECKPOINT_ANCHOR, checkpoint_for
from .. import plugin_runtime, plugins
from ..quiz_bank import quiz_items
from .courses import bound_workspace

router = APIRouter(prefix="/api", tags=["lessons"])

LESSON_RE = re.compile(r"^(\d+)-(.+)\.md$")
CONTENT_TYPES = {
    ".html": "text/html",
    ".css": "text/css",
    ".js": "text/javascript",
    ".json": "application/json",
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".svg": "image/svg+xml",
    ".gif": "image/gif",
    ".woff2": "font/woff2",
}


@router.get("/courses/{slug}/nodes/{node_id}/reading")
def read_lesson(slug: str, node_id: str, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        node, index = require_node(slug, node_id)
        if slug in course_jobs.unpublished_slugs() or node_id in course_jobs.unpublished_nodes(slug):
            raise HTTPException(404, "课件尚未发布")
        base = cs.subject_dir(slug).resolve()
        page = produce.existing_lesson_page(base, index, node_id).resolve()
        if not page.is_relative_to(base) or not page.is_file():
            raise HTTPException(404, "课件不存在")
        if not course_compiler.verified(base, index, node_id):
            raise HTTPException(409, "课件已改变或未完整发布，请重新准备。")
        content = page.read_bytes()
        checkpoint = checkpoint_for(node)
        fields = ("id", "anchor", "q", "opts", "ans", "why", "answer", "criteria", "expected_output", "tier", "hint",
                  "sample_code", "预测", "比对", "交付物", "证据")
        version, items = learning_activity.bank(slug, node_id)
        exercises = [{key: item[key] for key in fields if key in item}
                     for item in items.values()
                     if not checkpoint or item["anchor"] != CHECKPOINT_ANCHOR]
        facts = course_facts.load(base)
        environment_ids = node.get("environments") or []
        environment_specs = facts.plan.project.environments if facts else []
        fact_terms = list(getattr(facts, "terms", []) or []) if facts else []
        glossary_entries = glossary.from_facts(facts) if fact_terms else glossary.load(base)
        key_terms = [item.term for item in fact_terms if item.lesson == node_id]
        return {
            "markdown": content.decode("utf-8-sig"),
            "version": hashlib.sha256(content).hexdigest(),
            "practice_version": version,
            "signal": learning_activity.lesson_signal(slug, node_id, version, items),
            "concepts": node["concepts"],
            "prerequisites": [n["title"] for n in _node_map(slug).values() if n["id"] in node["prerequisites"]],
            "task": node["practice"],
            "terms": glossary.for_lesson(glossary_entries, node.get("concepts") or [], key_terms),
            "key_terms": key_terms,
            "environments": course_environments.cards(base, slug, environment_specs, environment_ids),
            "embedded_tools": [_embedded_tool_card(tool, slug) for tool in node.get("embedded_tools", [])],
            "exercises": exercises,
        }


class EmbeddedExecution(BaseModel):
    model_config = {"extra": "forbid"}
    inputs: dict[str, Any] = Field(default_factory=dict, max_length=16)


def _embedded_tool_card(tool: dict[str, Any], course: str) -> dict[str, Any]:
    entry = plugins.registry.entries.get(tool["plugin_id"])
    handler = entry.handler if entry else None
    ui = handler.describe() if isinstance(handler, plugin_runtime.EmbeddedHandler) else {}
    manifest = plugins.get_plugin(tool["plugin_id"])
    allowed = bool(manifest and manifest.status in {"runtime", "scaffold_runtime"}
                   and plugins.allowed(tool["plugin_id"], "embedded", course))
    return {"id": tool["id"], "plugin_id": tool["plugin_id"], "mode": tool["mode"],
            "title": tool["title"], "ui": ui, "available": allowed,
            "disabled_reason": None if allowed else "插件当前已停用、缺失或未获课程授权"}


@router.post("/courses/{slug}/nodes/{node_id}/plugins/{embed_id}/run")
def execute_embed(slug: str, node_id: str, embed_id: str, payload: EmbeddedExecution,
                  workspace: str | None = None) -> dict:
    with bound_workspace(workspace):
        reading = read_lesson(slug, node_id, workspace)
        tool = next((item for item in reading["embedded_tools"] if item["id"] == embed_id), None)
        if not tool:
            raise HTTPException(404, "本课时未注册此插件")
        entry = plugins.registry.entries.get(tool["plugin_id"])
        manifest = plugins.get_plugin(tool["plugin_id"])
        if (not entry or not manifest or manifest.kind != "embedded_tool"
                or manifest.status not in {"runtime", "scaffold_runtime"}
                or not plugins.allowed(tool["plugin_id"], "embedded", slug)):
            raise HTTPException(409, "该插件未启用执行器")
        handler = entry.handler
        if not isinstance(handler, plugin_runtime.EmbeddedHandler):
            raise HTTPException(409, "该插件没有课件执行接口")
        try:
            context = plugin_runtime.LessonContext(slug, node_id, embed_id, tool["mode"])
            result = handler.invoke(payload.inputs, context, int(manifest.limits.get("output_bytes", 65536)))
            return {"api_version": manifest.protocol, "plugin_id": manifest.id, "result": result}
        except plugin_runtime.PluginInputError as exc:
            raise HTTPException(422, str(exc)) from exc
        except plugin_runtime.PluginUnavailable as exc:
            raise HTTPException(503, str(exc)) from exc


@router.get("/courses/{slug}/glossary")
def get_glossary(slug: str, workspace: str | None = None) -> dict[str, Any]:
    with bound_workspace(workspace):
        require_subject(slug)
        base = cs.subject_dir(slug)
        facts = course_facts.load(base)
        entries = glossary.from_facts(facts) if facts is not None and getattr(facts, "terms", None) else glossary.load(base)
        return {"entries": [entry.as_dict() for entry in entries]}


def _node_map(slug: str) -> dict[str, dict[str, Any]]:
    curriculum = cs.get_curriculum(slug) or {}
    return {
        node.get("id"): node
        for node in (curriculum.get("nodes") or [])
        if isinstance(node, dict) and node.get("id")
    }


@router.get("/courses/{slug}/lessons")
def list_lessons(slug: str, workspace: str | None = None) -> dict[str, list[dict[str, Any]]]:
    with bound_workspace(workspace):
        require_subject(slug)
        if slug in course_jobs.unpublished_slugs():
            return {"lessons": []}
        pending = course_jobs.unpublished_nodes(slug)
        lessons_dir = cs.subject_dir(slug) / "lessons"
        nodes = _node_map(slug)
        # 渲染 html 已退役：课件清单直接列源文件
        items: list[dict[str, Any]] = []
        if lessons_dir.is_dir():
            for path in lessons_dir.glob("*.md"):
                match = LESSON_RE.match(path.name)
                if not match:
                    continue
                node_id = match.group(2)
                if node_id in pending or node_id not in nodes:
                    continue
                node = nodes.get(node_id)
                if not course_compiler.verified(lessons_dir.parent, int(match.group(1)), node_id):
                    continue
                items.append(
                    {
                        "seq": int(match.group(1)),
                        "node_id": node_id,
                        "file": f"lessons/{path.name}",
                        "title": (node or {}).get("title") or node_id,
                        "kind": (node or {}).get("kind"),
                        "status": (node or {}).get("status"),
                        "checkpoint_anchor": CHECKPOINT_ANCHOR if checkpoint_for(node or {}) else None,
                        "has_quiz": (lessons_dir / f"{path.stem}.quiz.json").is_file(),
                        "availability": produce.lesson_availability(
                            lessons_dir.parent, int(match.group(1)), node_id, (node or {}).get("kind") or "概念"
                        ),
                    }
                )
        items.sort(key=lambda item: item["seq"])
        return {"lessons": items}


@router.get("/courses/{slug}/nodes/{node_id}/materials")
def get_materials(slug: str, node_id: str, workspace: str | None = None) -> dict:
    with bound_workspace(workspace):
        subject = require_subject(slug)
        curriculum = cs.get_curriculum(slug) or {}
        node, index = require_node(slug, node_id, curriculum=curriculum)
        base = cs.subject_dir(slug)
        kind = node.get("kind") or "概念"
        page = produce.existing_lesson_page(base, index, node_id)
        file = page.relative_to(base).as_posix()
        artifact_index = int(page.name.partition("-")[0])
        availability = produce.lesson_availability(base, artifact_index, node_id, kind)
        readable = availability["state"] == "ready"
        pending = course_jobs.unpublished_nodes(slug)
        if slug in course_jobs.unpublished_slugs() or node_id in pending:
            availability = {"state": "unprepared", "missing": []}
            readable = False
        try:
            has_quiz = readable and any(question.get("q") for question in quiz_items(slug, node_id, index))
        except HTTPException as exc:
            if exc.status_code not in (409, 500):
                raise
            has_quiz = False
        previous = None
        if not readable:
            nodes = [item for item in curriculum.get("nodes", []) if isinstance(item, dict)]
            for position, item in enumerate(nodes[:index - 1], 1):
                if item["id"] in pending or not course_compiler.verified(base, position, item["id"]):
                    previous = {"id": item["id"], "title": item.get("title") or item["id"]}
                    break
        return {
            "seq": index, "node_id": node_id, "title": node.get("title") or node_id,
            "course_title": subject["name"], "file": file, "kind": kind,
            "status": node.get("status"), "checkpoint_anchor": CHECKPOINT_ANCHOR if checkpoint_for(node) else None,
            "has_quiz": has_quiz,
            "readable": readable, "availability": availability, "previous": previous,
        }


@router.get("/courses/{slug}/files/{file_path:path}")
def get_file(slug: str, file_path: str, workspace: str | None = None) -> Any:
    with bound_workspace(workspace):
        require_subject(slug)
        base = cs.subject_dir(slug).resolve()
        target = (base / file_path).resolve()
        if target != base and base not in target.parents:
            raise HTTPException(400, "路径越出科目目录")
        relative = target.relative_to(base).as_posix()
        if relative.startswith(("specs/", "manifests/", ".compile-")):
            raise HTTPException(404, "该文件不属于公开课件")
        if relative.startswith(("lab/", "lessons/")) and relative != "lab/README.md":
            pending = course_jobs.unpublished_nodes(slug)
            if slug in course_jobs.unpublished_slugs() or not any(
                relative in course_compiler.paths(i, key) and key not in pending and course_compiler.verified(base, i, key)
                for i, key in enumerate(_node_map(slug), 1)
            ):
                raise HTTPException(404, "课件未完整发布")
        if not target.is_file():
            if file_path == "index.html":
                return HTMLResponse(
                    f'<meta http-equiv="refresh" content="0;url=/courses?subject={slug}">',
                )
            raise HTTPException(404, f"文件不存在：{file_path}")
        media_type = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        return FileResponse(target, media_type=media_type)


@router.get("/courses/{slug}/attachments-area")
def list_attachments_area(slug: str, workspace: str | None = None) -> dict[str, Any]:
    """附件区清单：术语表、reference/ 本地资料、学习记录、会话摘要（内容经 /files/ 读）。"""
    with bound_workspace(workspace):
        require_subject(slug)
        base = cs.subject_dir(slug)

        def list_dir(name: str) -> list[str]:
            directory = base / name
            return sorted(path.name for path in directory.glob("*.md")) if directory.is_dir() else []

        return {
            "glossary": "GLOSSARY.md" if (base / "GLOSSARY.md").is_file() else None,
            "reference": list_dir("reference"),
            "learning_records": list_dir("learning-records"),
            "sessions": list_dir("sessions"),
        }


@router.get("/courses/assets/{file_path:path}")
def get_shared_asset(file_path: str, workspace: str | None = None) -> FileResponse:
    """课件里的 `../../../assets/...`（KaTeX/主题/sayo）落到这里：只认工作区 `.learning/assets`。

    仓库 `templates/assets` 那份回退已随上游退役一并删除——导出应用自带前端资源，
    共享资源由科目工作区自己提供。
    """
    name = file_path.replace("\\", "/")
    if name.startswith("/") or ".." in name.split("/"):
        raise HTTPException(400, "路径非法")
    with bound_workspace(workspace):
        base = (cs.workspace_dir() / ".learning" / "assets").resolve()
        target = (base / name).resolve()
        if target == base or base not in target.parents or not target.is_file():
            raise HTTPException(404, f"共享资源不存在：{file_path}")
        media_type = CONTENT_TYPES.get(target.suffix.lower(), "application/octet-stream")
        return FileResponse(target, media_type=media_type)


@router.get("/courses/{slug}/quiz/{node_id}")
def get_quiz(slug: str, node_id: str, workspace: str | None = None) -> dict[str, list[dict[str, Any]]]:
    with bound_workspace(workspace):
        require_subject(slug)
        _, index = require_node(slug, node_id)
        if slug in course_jobs.unpublished_slugs() or node_id in course_jobs.unpublished_nodes(slug):
            raise HTTPException(404, "课件尚未发布")
        return {"items": quiz_items(slug, node_id, index, include_ids=False)}
