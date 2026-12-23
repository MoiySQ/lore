"""Course companion environment declarations and safe runtime cards."""
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import urlsplit
from typing import Any, Iterable

from .course_facts import EnvironmentSpec
from .plugin_contracts import ProjectArtifact, manifest_for
from .config import load_settings


ENVIRONMENT_STATUSES = {"planned", "configured", "starting", "ready", "offline", "completed", "error"}
LOOPBACK_HOSTS = {"localhost", "127.0.0.1", "::1"}
MANAGED_KINDS = {"web_lab", "python_runtime", "node_runtime"}
STATIC_KINDS = {"data_workspace"}
EXTERNAL_KINDS = {"external", "generic"}


def safe_entry_url(value: str | None) -> str | None:
    """Return an entry URL only when it is an HTTP(S) loopback address."""
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        parsed = urlsplit(raw)
    except ValueError:
        return None
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
        return None
    if parsed.username or parsed.password or parsed.hostname.lower() not in LOOPBACK_HOSTS:
        return None
    return raw


def safe_workspace_path(base: Path, value: str | None) -> str | None:
    """Return a course-relative path, never an absolute or escaping path."""
    raw = str(value or "").strip()
    if not raw:
        return None
    try:
        candidate = (base / raw).resolve() if not Path(raw).is_absolute() else Path(raw).resolve()
        root = base.resolve()
    except OSError:
        return None
    if candidate == root or root not in candidate.parents:
        return None
    return candidate.relative_to(root).as_posix()


def _state(base: Path, environment_id: str) -> dict[str, Any]:
    try:
        from .environment_runtime import load_state

        return load_state(base, environment_id)
    except (ImportError, OSError, ValueError):
        path = base / ".lore" / "environments" / environment_id / "state.json"
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}


def environment_card(base: Path, slug: str, spec: EnvironmentSpec) -> dict[str, Any]:
    state = _state(base, spec.id)
    declared_url = safe_entry_url(spec.entry_url)
    state_url = safe_entry_url(state.get("entry_url"))
    external = spec.kind in EXTERNAL_KINDS
    static = spec.kind in STATIC_KINDS
    entry_url = None if (external or static) else state_url
    raw_status = state.get("status")
    if external:
        status = "external"
    elif static:
        status = "configured" if state or (base / ".lore" / "environments" / spec.id).exists() else "planned"
    else:
        status = raw_status if raw_status in ENVIRONMENT_STATUSES else ("configured" if entry_url else "planned")
    warnings: list[str] = []
    if external:
        warnings.append("该环境需按清单自行准备；Lore 不会创建虚拟机、安装调试器或提供课程未生成的样本")
    if spec.entry_url and not declared_url:
        warnings.append("声明的入口地址不是本机回环 HTTP(S)，已禁用点击跳转")
    if state.get("entry_url") and not state_url:
        warnings.append("插件状态中的入口地址不安全，已禁用点击跳转")
    artifacts = []
    try:
        manifest = json.loads((base / ".lore" / "environments" / spec.id / "manifest.json").read_text(encoding="utf-8"))
        for raw in manifest["artifacts"]:
            artifact = ProjectArtifact.model_validate(raw)
            path = safe_workspace_path(base, artifact.path)
            if artifact.produced_by == spec.project_plugin and path and (base / path).is_file():
                artifacts.append(artifact.model_dump(mode="json", exclude={"entry_url"}))
    except (OSError, ValueError, KeyError, TypeError):
        pass
    provider = manifest_for(spec.plugin)
    creator = manifest_for(spec.project_plugin)
    features = load_settings().get("features") or {}
    return {
        "id": spec.id,
        "name": spec.name,
        "kind": spec.kind,
        "purpose": spec.purpose,
        "runtime": spec.runtime,
        "status": status,
        "entry_url": entry_url,
        "entry_path": safe_workspace_path(base, state.get("entry_path") or spec.entry_path),
        "external": external,
        "setup": list(spec.setup),
        "verify": list(spec.verify),
        "cleanup": list(spec.cleanup),
        "network": spec.network,
        "resources": dict(spec.resources),
        "plugin": spec.plugin,
        "plugin_name": provider.display_name if provider else spec.plugin,
        "project_plugin": spec.project_plugin,
        "project_plugin_name": creator.display_name if creator else spec.project_plugin,
        "artifacts": artifacts,
        "can_open": bool(entry_url and status in {"starting", "ready"} and not (external or static)),
        "warnings": warnings,
        "pid": None if (external or static) else state.get("pid"),
        "health": ("external" if external else ("static" if static else state.get("health", "unknown"))),
        "error": None if (external or static) else state.get("error"),
        "last_health_check": state.get("last_health_check"),
        "actions": {
            "provision": not (external or static) and status in {"planned", "error"},
            "start": not (external or static) and status in {"planned", "configured", "offline", "error", "completed"}
            and (spec.kind != "web_lab" or bool(features.get("web_container_runtime"))),
            "run": False if (external or static) else bool(features.get("project_command_execution"))
            and status in {"configured", "offline", "completed"},
            "health": not (external or static) and status in {"configured", "starting", "ready", "offline", "error"},
            "stop": not (external or static) and status in {"starting", "ready"},
            "cleanup": not (external or static) and status != "planned",
        },
        "course_slug": slug,
    }


def cards(base: Path, slug: str, specs: Iterable[EnvironmentSpec],
          environment_ids: Iterable[str] | None = None) -> list[dict[str, Any]]:
    wanted = set(environment_ids or ())
    selected = [spec for spec in specs if environment_ids is None or spec.id in wanted]
    return [environment_card(base, slug, spec) for spec in selected]
