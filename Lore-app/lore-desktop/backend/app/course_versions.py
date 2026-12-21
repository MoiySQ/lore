"""Immutable course version metadata for plugin-enhanced redesigns."""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

from . import course_plugins


ROOT = ".lore/course-versions"


class CourseVersion(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    number: int
    parent_id: str | None = None
    created_at: float
    reason: str = "plugin enhancement"
    plugin_revision: int
    plugin_changes: list[dict[str, Any]] = Field(default_factory=list)
    affected_lessons: list[str] = Field(default_factory=list)
    progress_mapping: dict[str, str] = Field(default_factory=dict)
    bindings: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "active"
    regeneration_job_id: str | None = None
    regeneration_status: str = "not_started"


def _dir(base: Path) -> Path:
    return base / ROOT


def _path(base: Path, version_id: str) -> Path:
    return _dir(base) / f"{version_id}.json"


def _write(path: Path, value: BaseModel | dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    data = value.model_dump_json() if isinstance(value, BaseModel) else json.dumps(value, ensure_ascii=False, indent=2)
    temp.write_text(data, encoding="utf-8")
    os.replace(temp, path)


def list_versions(base: Path) -> list[CourseVersion]:
    result: list[CourseVersion] = []
    for path in sorted(_dir(base).glob("*.json")) if _dir(base).is_dir() else []:
        try:
            result.append(CourseVersion.model_validate_json(path.read_bytes()))
        except (OSError, ValueError):
            continue
    return sorted(result, key=lambda item: item.number, reverse=True)


def get(base: Path, version_id: str) -> CourseVersion | None:
    try:
        return CourseVersion.model_validate_json(_path(base, version_id).read_bytes())
    except (FileNotFoundError, OSError, ValueError):
        return None


def preview(base: Path, changes: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    state = course_plugins.load(base)
    current = {item.plugin_id: item for item in state.bindings}
    rows = changes or []
    affected: set[str] = set()
    normalized: list[dict[str, Any]] = []
    for raw in rows:
        plugin_id = str(raw.get("plugin_id") or "").strip()
        if not plugin_id:
            continue
        lessons = [str(item) for item in (raw.get("lessons") or []) if str(item)]
        normalized.append({**raw, "plugin_id": plugin_id, "lessons": lessons})
        affected.update(lessons)
    if not rows:
        for item in state.bindings:
            affected.update(item.lessons)
    if not affected:
        affected = {"*"}
    return {
        "current_revision": state.revision,
        "changes": normalized,
        "affected_lessons": sorted(affected),
        "requires_regeneration": bool(normalized),
        "existing_bindings": [item.model_dump(mode="json") for item in current.values()],
        "estimated_model_cost_usd": round(0.02 * len(affected) if affected != {"*"} else 0.0, 4),
    }


def create(base: Path, changes: list[dict[str, Any]] | None = None, *, reason: str = "plugin enhancement") -> CourseVersion:
    versions = list_versions(base)
    state = course_plugins.load(base)
    plan = preview(base, changes)
    parent = versions[0] if versions else None
    bindings = {item.plugin_id: item.model_dump(mode="json") for item in state.bindings}
    for change in plan["changes"]:
        plugin_id = change["plugin_id"]
        if change.get("enabled") is False and plugin_id in bindings:
            bindings[plugin_id]["enabled"] = False
        elif plugin_id in bindings:
            bindings[plugin_id].update({key: value for key, value in change.items()
                                        if key in {"version", "enabled", "design_enabled", "scopes", "lessons"}})
    next_state = course_plugins.CoursePluginState(
        revision=state.revision + 1,
        bindings=[
            course_plugins.CoursePluginBinding.model_validate(item)
            for item in bindings.values()
        ],
    )
    course_plugins.save(base, next_state)
    version = CourseVersion(
        id=f"v-{uuid4().hex[:12]}",
        number=(parent.number + 1 if parent else 1),
        parent_id=parent.id if parent else None,
        created_at=time.time(),
        reason=reason,
        plugin_revision=next_state.revision,
        plugin_changes=plan["changes"],
        affected_lessons=plan["affected_lessons"],
        progress_mapping={lesson: lesson for lesson in plan["affected_lessons"] if lesson != "*"},
        bindings=list(bindings.values()),
    )
    _write(_path(base, version.id), version)
    return version


def update_regeneration(base: Path, version_id: str, *, job_id: str | None,
                        status: str) -> CourseVersion:
    version = get(base, version_id)
    if version is None:
        raise ValueError("课程版本不存在")
    updated = version.model_copy(update={
        "regeneration_job_id": job_id,
        "regeneration_status": status,
    })
    _write(_path(base, version.id), updated)
    return updated


def restore(base: Path, version_id: str) -> CourseVersion:
    version = get(base, version_id)
    if version is None:
        raise ValueError("课程版本不存在")
    state = course_plugins.CoursePluginState(
        revision=course_plugins.load(base).revision + 1,
        bindings=[course_plugins.CoursePluginBinding.model_validate(item) for item in version.bindings],
    )
    course_plugins.save(base, state)
    return version
