from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import plugins
from ..plugin_contracts import PluginSurface

router = APIRouter(prefix="/api/plugins", tags=["plugins"])


@router.get("")
def get_plugins() -> dict[str, object]:
    return {"api_version": "lore.plugin.v1", "plugins": plugins.list_plugins()}


@router.get("/{plugin_id}/health")
def plugin_health(plugin_id: str) -> dict[str, object]:
    return plugins.health(plugin_id)


class PluginPolicyPatch(BaseModel):
    enabled: bool | None = None
    design_enabled: bool | None = None
    scopes: list[str] | None = Field(default=None, max_length=4)
    courses: list[str] | None = None
    excluded_courses: list[str] | None = None
    expected_revision: int | None = None


@router.get("/policies")
def get_policies() -> dict[str, object]:
    from .. import plugin_policies
    state = plugin_policies.load()
    return {"revision": state.revision, "policies": {key: value.model_dump(mode="json")
            for key, value in state.policies.items()}}


@router.patch("/{plugin_id}/policy")
def patch_policy(plugin_id: str, payload: PluginPolicyPatch) -> dict[str, object]:
    if plugins.get_plugin(plugin_id) is None:
        raise HTTPException(404, "插件不存在")
    from .. import plugin_policies
    patch = payload.model_dump(exclude_none=True, exclude={"expected_revision"})
    try:
        state = plugin_policies.update(plugin_id, patch, payload.expected_revision)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return {"revision": state.revision, "policy": state.policies[plugin_id].model_dump(mode="json")}


class CourseBindingRequest(BaseModel):
    version: str
    enabled: bool = True
    design_enabled: bool = False
    scopes: list[PluginSurface] = Field(default_factory=list, max_length=5)
    lessons: list[str] = Field(default_factory=list)
    source: str = "manual"


class CourseVersionRequest(BaseModel):
    changes: list[dict[str, object]] = Field(default_factory=list, max_length=64)
    reason: str = Field(default="plugin enhancement", max_length=200)
    regenerate: bool = False


@router.get("/courses/{slug}/bindings")
def get_course_bindings(slug: str, workspace: str | None = None) -> dict[str, object]:
    from .. import course_plugins, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        base = cs.subject_dir(slug)
        state = course_plugins.load(base)
        return {"revision": state.revision, "bindings": [item.model_dump(mode="json") for item in state.bindings],
                "candidates": course_plugins.candidate_plugins(base, slug)}


@router.get("/courses/{slug}/enhancements")
def get_course_enhancements(slug: str, workspace: str | None = None) -> dict[str, object]:
    from .. import course_plugins, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        base = cs.subject_dir(slug)
        from .. import course_versions
        preview = course_versions.preview(base)
        return {"course": slug, "model_calls": 0, "candidates": course_plugins.candidate_plugins(base, slug),
                "safe_to_apply": True,
                "preview": preview,
                "note": "增强先创建课程版本。旧版本课件和学习进度保持可读。"}


@router.get("/courses/{slug}/versions")
def get_course_versions(slug: str, workspace: str | None = None) -> dict[str, object]:
    from .. import course_versions, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        return {"course": slug, "versions": [item.model_dump(mode="json")
                for item in course_versions.list_versions(cs.subject_dir(slug))]}


@router.post("/courses/{slug}/versions/preview")
def preview_course_version(slug: str, payload: CourseVersionRequest,
                           workspace: str | None = None) -> dict[str, object]:
    from .. import course_versions, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        return course_versions.preview(cs.subject_dir(slug), payload.changes)


@router.post("/courses/{slug}/versions")
def create_course_version(slug: str, payload: CourseVersionRequest,
                          workspace: str | None = None) -> dict[str, object]:
    from .. import course_jobs, course_versions, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        base = cs.subject_dir(slug)
        version = course_versions.create(base, payload.changes, reason=payload.reason)
        if payload.regenerate and version.affected_lessons != ["*"]:
            try:
                job = course_jobs.enqueue_filtered_regeneration(
                    slug, version.affected_lessons, reason=payload.reason
                )
                version = course_versions.update_regeneration(
                    base, version.id, job_id=job["id"], status="queued"
                )
            except HTTPException:
                version = course_versions.update_regeneration(
                    base, version.id, job_id=None, status="blocked"
                )
                raise
        return version.model_dump(mode="json")


@router.post("/courses/{slug}/versions/{version_id}/regenerate", status_code=202)
def regenerate_course_version(slug: str, version_id: str, workspace: str | None = None) -> dict[str, object]:
    from .. import course_jobs, course_versions, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        base = cs.subject_dir(slug)
        version = course_versions.get(base, version_id)
        if version is None:
            raise HTTPException(404, "课程版本不存在")
        if version.affected_lessons == ["*"]:
            raise HTTPException(422, "此版本影响范围未细分，暂不自动重生成全课")
        try:
            job = course_jobs.enqueue_filtered_regeneration(
                slug, version.affected_lessons, reason=version.reason
            )
        except HTTPException as exc:
            course_versions.update_regeneration(base, version.id, job_id=None, status="blocked")
            raise exc
        updated = course_versions.update_regeneration(
            base, version.id, job_id=job["id"], status="queued"
        )
        return {"version": updated.model_dump(mode="json"), "job": job}


@router.post("/courses/{slug}/versions/{version_id}/restore")
def restore_course_version(slug: str, version_id: str, regenerate: bool = False,
                           workspace: str | None = None) -> dict[str, object]:
    from .. import course_jobs, course_versions, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        try:
            version = course_versions.restore(cs.subject_dir(slug), version_id)
        except ValueError as exc:
            raise HTTPException(404, str(exc)) from exc
        result: dict[str, object] = {"restored": version.model_dump(mode="json")}
        if regenerate and version.affected_lessons != ["*"]:
            try:
                job = course_jobs.enqueue_filtered_regeneration(
                    slug, version.affected_lessons, reason="恢复课程版本"
                )
                version = course_versions.update_regeneration(
                    cs.subject_dir(slug), version.id, job_id=job["id"], status="queued"
                )
                result.update({"restored": version.model_dump(mode="json"), "job": job})
            except HTTPException:
                course_versions.update_regeneration(
                    cs.subject_dir(slug), version.id, job_id=None, status="blocked"
                )
                raise
        return result


@router.put("/courses/{slug}/bindings/{plugin_id}")
def bind_course_plugin(slug: str, plugin_id: str, payload: CourseBindingRequest,
                       workspace: str | None = None) -> dict[str, object]:
    from .. import course_plugins, curriculum_store as cs, plugins
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        manifest = plugins.get_plugin(plugin_id)
        if manifest is None or manifest.status not in {"runtime", "scaffold_runtime"}:
            raise HTTPException(409, "插件当前不可绑定")
        if not plugins.allowed(plugin_id, "course", slug):
            raise HTTPException(409, "插件已停用或未获课程授权")
        scopes = payload.scopes or ["course"]
        if "course" not in scopes or not set(scopes).issubset(manifest.surfaces):
            raise HTTPException(422, "课程插件绑定位置未被插件清单声明")
        state = course_plugins.upsert(cs.subject_dir(slug), course_plugins.CoursePluginBinding(
            plugin_id=plugin_id, version=payload.version, enabled=payload.enabled,
            design_enabled=payload.design_enabled, scopes=scopes, lessons=payload.lessons,
            attached_at=__import__("time").time(), source=payload.source,
        ))
        return {"revision": state.revision, "bindings": [item.model_dump(mode="json") for item in state.bindings]}


@router.patch("/courses/{slug}/bindings/{plugin_id}")
def toggle_course_plugin(slug: str, plugin_id: str, payload: dict[str, bool],
                         workspace: str | None = None) -> dict[str, object]:
    from .. import course_plugins, curriculum_store as cs
    from .courses import bound_workspace
    from ..common import require_subject
    with bound_workspace(workspace):
        require_subject(slug)
        state = course_plugins.toggle(cs.subject_dir(slug), plugin_id, bool(payload.get("enabled", False)))
        return {"revision": state.revision, "bindings": [item.model_dump(mode="json") for item in state.bindings]}
