"""Versioned course plugin bindings kept separate from signed course facts."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

FILE = ".lore/plugin-bindings.json"


class CoursePluginBinding(BaseModel):
    model_config = ConfigDict(extra="forbid")

    plugin_id: str
    version: str
    enabled: bool = True
    design_enabled: bool = False
    scopes: list[str] = Field(default_factory=list)
    lessons: list[str] = Field(default_factory=list)
    attached_at: float
    source: str = "manual"


class CoursePluginState(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: int = 0
    bindings: list[CoursePluginBinding] = Field(default_factory=list)


def load(base: Path) -> CoursePluginState:
    try:
        return CoursePluginState.model_validate_json((base / FILE).read_bytes())
    except (FileNotFoundError, OSError, ValueError):
        return CoursePluginState()


def save(base: Path, state: CoursePluginState) -> CoursePluginState:
    target = base / FILE
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    temporary.write_text(state.model_dump_json(), encoding="utf-8")
    os.replace(temporary, target)
    return state


def upsert(base: Path, binding: CoursePluginBinding) -> CoursePluginState:
    state = load(base)
    items = [item for item in state.bindings if item.plugin_id != binding.plugin_id]
    items.append(binding)
    return save(base, state.model_copy(update={"revision": state.revision + 1, "bindings": items}))


def toggle(base: Path, plugin_id: str, enabled: bool) -> CoursePluginState:
    state = load(base)
    items = [item.model_copy(update={"enabled": enabled}) if item.plugin_id == plugin_id else item for item in state.bindings]
    return save(base, state.model_copy(update={"revision": state.revision + 1, "bindings": items}))


def candidate_plugins(base: Path, course: str) -> list[dict[str, Any]]:
    from . import plugins
    bound = {item.plugin_id for item in load(base).bindings}
    return [
        {"plugin_id": item.id, "display_name": item.display_name, "version": item.version,
         "kind": item.kind, "already_bound": item.id in bound,
         "surfaces": item.surfaces,
         "reason": "当前课程尚未绑定，授权后可作为增强能力",
         "enhancement_type": "direct_attach" if item.kind == "embedded_tool" else "scoped_attach",
         "estimated_model_cost_usd": 0.0}
        for item in (plugins.registry.manifest(key) for key in plugins.registry.entries)
        if item and item.status in {"runtime", "scaffold_runtime"}
        and "course" in item.surfaces and item.id not in bound
    ]
