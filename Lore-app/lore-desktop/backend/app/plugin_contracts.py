"""Stable contracts shared by the plugin registry, course facts and UI.

The course model may request a plugin through these small declarative records.
Plugins remain registered in one registry and receive only structured inputs.
They never receive model supplied shell commands, absolute paths or public
listen addresses.
"""
from __future__ import annotations

from pathlib import PureWindowsPath
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, PrivateAttr, ValidationInfo, field_validator, model_serializer, model_validator


PluginKind = Literal[
    "course_planner",
    "environment_provider",
    "validation_runtime",
    "project_scaffolder",
    "embedded_tool",
    "assessment_provider",
    "resource_provider",
    "browser_bridge",
]
PluginSurface = Literal["course", "lesson", "environment", "artifact", "embedded"]
PluginScope = PluginSurface
ArtifactKind = Literal[
    "source", "web_app", "dataset", "notebook", "image", "report", "archive", "workspace",
]
EmbeddedMode = Literal["form", "code_runner", "preview", "terminal", "simulator", "dataset_viewer", "image_viewer"]
ValidationActionKind = Literal[
    "python_check",
    "python_syntax_check",
    "file_exists",
    "text_match",
    "json_match",
    "artifact_check",
]
PROTOCOL = "lore.plugin.v1"


class PluginPolicy(BaseModel):
    """User policy. It is separate from a course's declarative binding."""

    model_config = ConfigDict(extra="forbid")

    enabled: bool = True
    design_enabled: bool = True
    scopes: list[PluginScope] = Field(default_factory=lambda: ["course", "lesson", "environment", "artifact", "embedded"])
    courses: list[str] = Field(default_factory=list, max_length=240)
    excluded_courses: list[str] = Field(default_factory=list, max_length=240)


def policy_allows(policy: PluginPolicy | None, plugin_id: str, scope: PluginScope,
                  course: str | None = None) -> bool:
    if policy is None or not policy.enabled or scope not in policy.scopes:
        return False
    if course and (course in policy.excluded_courses or
                   (policy.courses and course not in policy.courses)):
        return False
    return True


class PluginManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    version: str = Field(min_length=1, max_length=32)
    kind: PluginKind
    display_name: str = Field(min_length=1, max_length=80)
    description: str = Field(min_length=1, max_length=500)
    capabilities: list[str] = Field(default_factory=list, max_length=32)
    permissions: list[str] = Field(default_factory=list, max_length=16)
    limits: dict[str, int | float | str] = Field(default_factory=dict, max_length=16)
    protocol: str = Field(default=PROTOCOL, max_length=80)
    status: Literal["runtime", "scaffold_runtime", "planned", "disabled"] = "planned"
    entrypoint: Literal["internal", "local_process", "browser", "remote"] = "internal"
    surfaces: list[PluginSurface] = Field(default_factory=list, max_length=8)
    supported_environment_kinds: list[str] = Field(default_factory=list, max_length=16)
    artifact_types: list[ArtifactKind] = Field(default_factory=list, max_length=16)
    embedded_surfaces: list[EmbeddedMode] = Field(default_factory=list, max_length=8)
    health_checks: list[str] = Field(default_factory=list, max_length=12)
    config_schema: dict[str, Any] = Field(default_factory=dict)

    @model_validator(mode="before")
    @classmethod
    def fill_legacy_surfaces(cls, value: Any) -> Any:
        """Keep old manifests readable while making registration locations explicit."""
        if not isinstance(value, dict) or "surfaces" in value:
            return value
        kind = value.get("kind")
        defaults: dict[str, list[str]] = {
            "embedded_tool": ["lesson", "embedded"],
            "environment_provider": ["course", "environment"],
            "project_scaffolder": ["course", "environment", "artifact"],
            "browser_bridge": ["lesson", "embedded"],
            "resource_provider": ["course", "artifact"],
            "course_planner": ["course"],
            "assessment_provider": ["course", "lesson"],
        }
        return {**value, "surfaces": defaults.get(kind, [])}

    @field_validator("surfaces")
    @classmethod
    def unique_surfaces(cls, value: list[PluginSurface]) -> list[PluginSurface]:
        return list(dict.fromkeys(value))


class PluginUse(BaseModel):
    """A course or lesson's approved use of one registered plugin."""

    model_config = ConfigDict(extra="forbid")

    plugin_id: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    purpose: str = Field(min_length=1, max_length=500)
    scope: PluginScope = "course"
    capabilities: list[str] = Field(default_factory=list, max_length=16)
    config: dict[str, str | int | float | bool] = Field(default_factory=dict, max_length=24)

    @field_validator("capabilities")
    @classmethod
    def unique_capabilities(cls, value: list[str]) -> list[str]:
        return list(dict.fromkeys(item.strip() for item in value if item.strip()))


class ValidationAction(BaseModel):
    """A structured, bounded action executed by Lore's internal validator."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    id: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    kind: ValidationActionKind
    input: dict[str, Any] = Field(default_factory=dict, max_length=16)
    expected: dict[str, Any] = Field(default_factory=dict, max_length=16)
    timeout_seconds: int = Field(default=10, ge=1, le=30)


class ValidationPlan(BaseModel):
    """The immutable set of checks generated for one course artifact."""

    model_config = ConfigDict(extra="forbid", strict=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    course: str = Field(min_length=1, max_length=160)
    lesson_id: str = Field(min_length=1, max_length=160)
    workspace_kind: str = Field(min_length=1, max_length=80)
    actions: list[ValidationAction] = Field(default_factory=list, max_length=32)
    source: Literal["course_generation", "lesson_generation", "manual_recheck"] = "lesson_generation"


class ValidationEvidence(BaseModel):
    """Bounded evidence for one action. Paths are always workspace relative."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    action_id: str
    status: Literal["passed", "failed", "skipped", "blocked"]
    stdout: str = Field(default="", max_length=20000)
    stderr: str = Field(default="", max_length=20000)
    exit_code: int | None = None
    files: list[str] = Field(default_factory=list, max_length=64)
    observations: dict[str, Any] = Field(default_factory=dict, max_length=24)
    error: str | None = Field(default=None, max_length=500)
    started_at: str
    finished_at: str


class ValidationRun(BaseModel):
    """Persisted validation outcome consumed by course quality surfaces."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    id: str
    plan_id: str
    lesson_id: str
    status: Literal["passed", "partial", "failed", "blocked", "unverified"]
    execution_status: Literal["passed", "partial", "failed", "skipped"] = "skipped"
    evidence: list[ValidationEvidence] = Field(default_factory=list, max_length=32)
    workspace_relative_path: str = Field(default=".lore/validation-runs", max_length=512)
    runtime_version: str = Field(min_length=1, max_length=80)
    started_at: str
    finished_at: str


class ProjectArtifact(BaseModel):
    """A file or runnable output produced by a plugin in the course workspace."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    name: str = Field(min_length=1, max_length=160)
    kind: ArtifactKind
    path: str | None = Field(default=None, max_length=512)
    entry_url: str | None = Field(default=None, max_length=2048)
    produced_by: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    lesson_ids: list[str] = Field(default_factory=list, max_length=120)
    verification: list[str] = Field(default_factory=list, max_length=16)
    status: Literal["planned", "created", "ready", "failed"] = "planned"

    @field_validator("path")
    @classmethod
    def relative_path_only(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.replace("\\", "/").strip()
        path = PureWindowsPath(normalized)
        if not path.parts or path.anchor or ".." in path.parts or ":" in normalized:
            raise ValueError("产物路径必须是课程工作区内的相对路径")
        return normalized


class EmbeddedPlugin(BaseModel):
    """A safe plugin surface compiled into a lesson reader."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    plugin_id: str = Field(pattern=r"^[a-z][a-z0-9.-]{1,63}$")
    mode: EmbeddedMode
    title: str = Field(min_length=1, max_length=120)
    _historical: dict[str, Any] = PrivateAttr(default_factory=dict)

    @model_validator(mode="wrap")
    @classmethod
    def stored_shape(cls, value, handler, info: ValidationInfo):
        # Retain the historical bytes for scope verification only. These are
        # never consulted for permissions, routing, or handler schemas.
        if isinstance(value, dict) and (info.context or {}).get("stored"):
            keys = {"lesson_ids", "permissions", "input_schema", "output_schema"} & value.keys()
            result = handler({k: v for k, v in value.items() if k not in keys})
            result._historical = {k: value[k] for k in keys}
            return result
        return handler(value)

    @model_serializer(mode="wrap")
    def canonical_record(self, handler):
        return {**handler(self), **self._historical}


def manifest_for(plugin_id: str) -> PluginManifest | None:
    from .plugins import registry
    return registry.manifest(plugin_id)


def validate_plugin_use(use: PluginUse) -> None:
    manifest = manifest_for(use.plugin_id)
    if manifest is None:
        raise ValueError(f"未注册插件 {use.plugin_id}")
    if manifest.status not in {"runtime", "scaffold_runtime"}:
        raise ValueError(f"插件 {use.plugin_id} 尚未启用")
    if use.config:
        raise ValueError("课程声明不能指定插件配置")
    if use.scope not in manifest.surfaces:
        raise ValueError(f"插件 {use.plugin_id} 未声明可注册到 {use.scope} 位置")
    unknown = set(use.capabilities) - set(manifest.capabilities)
    if unknown:
        raise ValueError(f"插件 {use.plugin_id} 不支持能力 {sorted(unknown)}")


def validate_embedded_plugin(embed: EmbeddedPlugin) -> None:
    """Validate a lesson embed against the single registered manifest."""
    manifest = manifest_for(embed.plugin_id)
    if manifest is None or manifest.kind != "embedded_tool" or "embedded" not in manifest.surfaces:
        raise ValueError(f"课件内嵌插件未注册或类型错误：{embed.plugin_id}")
    if embed.mode not in manifest.embedded_surfaces:
        raise ValueError(f"插件 {embed.plugin_id} 不支持课件组件 {embed.mode}")
    if manifest.status not in {"runtime", "scaffold_runtime"}:
        raise ValueError(f"插件 {embed.plugin_id} 尚未启用")


def registered_plugin_ids() -> tuple[str, ...]:
    """Return the immutable registry keys used by validation and the UI."""
    from .plugins import registry
    return tuple(registry.entries)
