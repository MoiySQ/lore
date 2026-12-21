"""Typed, in-process extension points. Only application code constructs a registry."""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any, Generic, TYPE_CHECKING, TypeVar

from pydantic import BaseModel, ConfigDict, ValidationError

from .plugin_contracts import PROTOCOL, EmbeddedMode, PluginManifest

if TYPE_CHECKING:
    from .course_facts import EnvironmentSpec


class PluginData(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False, validate_default=True)


class PluginInputError(ValueError):
    """Safe, learner-facing error. Other implementation exceptions stay private."""


class PluginUnavailable(RuntimeError):
    pass


@dataclass(frozen=True)
class LessonContext:
    course: str
    node: str
    embed: str
    mode: EmbeddedMode


Inputs = TypeVar("Inputs", bound=PluginData)


def _size(value: Any) -> int:
    return len(json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode())


@dataclass(frozen=True)
class EmbeddedHandler(Generic[Inputs]):
    inputs: type[Inputs]
    outputs: type[PluginData]
    run: Callable[[Inputs, LessonContext], dict[str, Any]]
    action: str = "运行"

    def describe(self) -> dict[str, Any]:
        return {"input_schema": self.inputs.model_json_schema(),
                "output_schema": self.outputs.model_json_schema(mode="serialization"), "action": self.action}

    def invoke(self, values: dict[str, Any], context: LessonContext, output_limit: int) -> dict[str, Any]:
        try:
            if _size(values) > 65536:
                raise PluginInputError("插件输入超过 64 KiB")
            inputs = self.inputs.model_validate(values, strict=True)
        except ValidationError as exc:
            field = ".".join(map(str, exc.errors()[0]["loc"]))
            raise PluginInputError(f"请检查插件输入字段 {field}") from exc
        except (UnicodeError, RecursionError, OverflowError) as exc:
            raise PluginInputError("插件输入格式无效") from exc
        try:
            result = self.outputs.model_validate(self.run(inputs, context), strict=True).model_dump(mode="json")
            if _size(result) > output_limit:
                raise PluginUnavailable("插件输出超过大小限制")
            return result
        except (PluginInputError, PluginUnavailable):
            raise
        except Exception as exc:
            raise PluginUnavailable("插件运行失败或返回的数据格式不正确") from exc


Lifecycle = Callable[[Path, str, "EnvironmentSpec"], dict[str, Any]]


@dataclass(frozen=True)
class EnvironmentHandler:
    provision: Lifecycle
    start: Lifecycle
    health: Lifecycle
    stop: Lifecycle
    cleanup: Lifecycle


@dataclass(frozen=True)
class ProjectHandler:
    create: Callable[[Path, Path, EnvironmentSpec], Path]
    run: Callable[..., dict[str, Any]] | None = None


@dataclass(frozen=True)
class ValidationHandler:
    """Internal course validation extension.

    The handler is intentionally callable only from application code. It does
    not expose a command or workspace parameter to an untrusted caller.
    """

    run: Callable[..., Any]


@dataclass(frozen=True)
class Registration:
    manifest: PluginManifest
    handler: EmbeddedHandler | EnvironmentHandler | ProjectHandler | ValidationHandler | None = None
    check: Callable[[], bool] | None = None

    def validate(self) -> None:
        m, handler = self.manifest, self.handler
        if m.protocol != PROTOCOL:
            raise ValueError(f"{m.id} 不支持协议 {m.protocol}")
        if m.status in {"planned", "disabled"}:
            if handler is not None:
                raise ValueError(f"{m.id} 未启用，不能绑定执行器")
            return
        if m.entrypoint != "internal" or not m.capabilities:
            raise ValueError(f"{m.id} 需要内部入口和明确能力")
        if self.check is not None and not callable(self.check):
            raise ValueError(f"{m.id} 健康检查无效")
        if m.kind == "embedded_tool" and isinstance(handler, EmbeddedHandler):
            if "embedded" not in m.surfaces or not m.embedded_surfaces or m.permissions or not callable(handler.run):
                raise ValueError(f"{m.id} 需要组件模式、有效处理函数，且不能申请本机权限")
            for model in (handler.inputs, handler.outputs):
                if not issubclass(model, PluginData) or model.model_config.get("extra") != "forbid":
                    raise ValueError(f"{m.id} 必须使用严格的 PluginData")
            schema = handler.describe()["input_schema"]
            if "code_runner" in m.embedded_surfaces and schema["properties"].get("code", {}).get("type") != "string":
                raise ValueError(f"{m.id} 代码组件需要 code 字符串字段")
            limit = m.limits.get("output_bytes", 65536)
            if type(limit) is not int or not 0 < limit <= 65536:
                raise ValueError(f"{m.id} 输出限制必须为 1 到 65536 字节")
            return
        if m.kind == "validation_runtime" and isinstance(handler, ValidationHandler):
            if not {"environment", "lesson", "artifact"}.issubset(set(m.surfaces)):
                raise ValueError(f"{m.id} 必须声明 environment、lesson、artifact 注册位置")
            if not {"validation.run", "validation.inspect"}.issubset(set(m.capabilities)):
                raise ValueError(f"{m.id} 缺少验证运行能力")
            if callable(handler.run):
                return
        if not m.surfaces or not m.supported_environment_kinds:
            raise ValueError(f"{m.id} 注册位置或环境类型错误")
        if m.kind == "environment_provider" and isinstance(handler, EnvironmentHandler):
            if "environment" not in m.surfaces:
                raise ValueError(f"{m.id} 必须声明 environment 注册位置")
            if (all(callable(fn) for fn in vars(handler).values())
                    and all(f"environment.{op}" in m.capabilities for op in ("create", "start", "health", "stop", "cleanup"))):
                return
        if m.kind == "project_scaffolder" and isinstance(handler, ProjectHandler):
            if "artifact" not in m.surfaces:
                raise ValueError(f"{m.id} 必须声明 artifact 注册位置")
            if (callable(handler.create) and "project.create" in m.capabilities
                    and (handler.run is None or "project.run" in m.capabilities)):
                return
        raise ValueError(f"{m.id} 缺少匹配的处理函数或能力")


class Registry:
    def __init__(self, registrations: Iterable[Registration]):
        entries: dict[str, Registration] = {}
        items = tuple(registrations)
        for entry in items:
            key = entry.manifest.id
            if key in entries:
                raise ValueError(f"重复注册插件 {key}")
            entries[key] = entry
        for entry in items:
            key = entry.manifest.id
            entry.validate()
        self.entries = MappingProxyType(entries)

    def manifest(self, plugin_id: str) -> PluginManifest | None:
        entry = self.entries.get(plugin_id)
        return entry.manifest if entry else None
