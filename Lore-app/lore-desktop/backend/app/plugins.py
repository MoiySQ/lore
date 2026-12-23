"""The one trusted plugin registry used by validation, APIs and runtimes."""
from __future__ import annotations

import sys
from typing import Any

from .plugin_contracts import PluginManifest
from .plugin_runtime import EmbeddedHandler, EnvironmentHandler, ProjectHandler, Registration, Registry, ValidationHandler


def _build_registry() -> Registry:
    from . import embedded_languages, environment_runtime, project_scaffolder, course_validation_runtime
    from .plugin_runtime import PluginData

    class PythonInput(PluginData):
        code: str
        language: str = "python"

    class PythonOutput(PluginData):
        output: str

    python = Registration(
        PluginManifest(
            id="python-runner", version="1.0", kind="embedded_tool",
            display_name="Python 实时运行器",
            description="在课件中执行 Python、JavaScript、TypeScript 和 Bash 的受限基础示例。",
            capabilities=["execute.python", "execute.javascript", "execute.typescript", "execute.bash"],
            status="runtime", surfaces=["lesson", "embedded"], embedded_surfaces=["code_runner"],
            artifact_types=["report", "source"],
            health_checks=["python"],
        ),
        EmbeddedHandler(PythonInput, PythonOutput,
                        lambda value, context: {"output": embedded_languages.run(value.language, value.code)}),
        lambda: sys.version_info >= (3, 10),
    )
    environment = Registration(
        PluginManifest(
            id="environment-orchestrator", version="1.0", kind="environment_provider",
            display_name="课程环境编排器",
            description="按课程环境声明创建、启动、检查、停止和清理本地实践环境。",
            capabilities=["environment.create", "environment.start", "environment.health",
                          "environment.stop", "environment.cleanup"],
            permissions=["workspace.read", "workspace.write", "localhost.bind"],
            limits={"timeout_seconds": 60, "output_bytes": 20000, "max_environments": 8},
            status="runtime", supported_environment_kinds=["web_lab", "python_runtime", "node_runtime",
                                                          "data_workspace", "generic", "external"],
            surfaces=["course", "environment"],
            artifact_types=["workspace", "web_app", "source", "report"], health_checks=["python", "localhost"],
        ),
        EnvironmentHandler(environment_runtime.provision, environment_runtime.start,
                           environment_runtime.health, environment_runtime.stop, environment_runtime.cleanup),
    )
    validation = Registration(
        PluginManifest(
            id="course-validation-runtime", version="1.0", kind="validation_runtime",
            display_name="课程验证运行时",
            description="对课程示例和受控课件产物执行结构化验证并保存可复核证据。",
            capabilities=["validation.run", "validation.inspect", "validation.match", "validation.collect_artifact"],
            permissions=["workspace.read", "workspace.write"],
            limits={"timeout_seconds": 30, "output_bytes": 20000, "max_files": 200},
            status="runtime", surfaces=["environment", "lesson", "artifact"],
            artifact_types=["report", "source", "workspace"], health_checks=["python"],
        ),
        ValidationHandler(course_validation_runtime.validate_lesson_spec),
        lambda: sys.version_info >= (3, 10),
    )
    scaffolder = Registration(
        PluginManifest(
            id="project-scaffolder", version="1.0", kind="project_scaffolder",
            display_name="课程项目创建器",
            description="根据课程方向生成受控的课程项目目录，并在开启实验功能后提供项目运行能力。",
            capabilities=["project.create", "project.manifest", "project.verify", "project.run"],
            permissions=["workspace.read", "workspace.write"],
            limits={"timeout_seconds": 60, "max_files": 200, "max_bytes": 2000000},
            status="runtime", supported_environment_kinds=["web_lab", "python_runtime", "node_runtime",
                                                          "data_workspace", "generic", "external"],
            surfaces=["course", "environment", "artifact"],
            artifact_types=["workspace", "web_app", "source", "report"], health_checks=["python"],
        ),
        ProjectHandler(project_scaffolder.create, project_scaffolder.run),
    )
    return Registry((environment, validation, scaffolder, python))


registry = _build_registry()


def list_plugins() -> list[dict[str, Any]]:
    from . import plugin_policies
    policies = plugin_policies.load()
    return [{**entry.manifest.model_dump(mode="json"),
             "policy": policies.policies.get(entry.manifest.id, plugin_policies.PluginPolicy()).model_dump(mode="json")}
            for entry in registry.entries.values()]


def get_plugin(plugin_id: str) -> PluginManifest | None:
    return registry.manifest(plugin_id)


def validate_use(use) -> None:
    from .plugin_contracts import validate_plugin_use
    validate_plugin_use(use)


def planning_rule() -> str:
    from . import plugin_policies
    policies = plugin_policies.load().policies
    embeds = [
        f"{entry.manifest.id}、模式 {','.join(entry.manifest.embedded_surfaces)}"
        for entry in registry.entries.values()
        if entry.manifest.kind == "embedded_tool" and entry.manifest.status in {"runtime", "scaffold_runtime"}
        and policies.get(entry.manifest.id, plugin_policies.PluginPolicy()).enabled
        and policies.get(entry.manifest.id, plugin_policies.PluginPolicy()).design_enabled
    ]
    return "可用课件内嵌插件仅限已注册运行器：" + "；".join(embeds) + "。只有当前课确实使用插件时才声明，未使用时保持列表为空。"


def health(plugin_id: str) -> dict[str, Any]:
    plugin = get_plugin(plugin_id)
    entry = registry.entries.get(plugin_id)
    if plugin is None or entry is None:
        return {"id": plugin_id, "status": "missing", "ok": False}
    checks: dict[str, bool] = {}
    if "python" in plugin.health_checks:
        checks["python"] = sys.version_info >= (3, 10)
    if "localhost" in plugin.health_checks:
        checks["localhost"] = _loopback_available()
    if plugin.status == "planned":
        checks["configured"] = False
    if entry.check is not None:
        checks["handler"] = bool(entry.check())
    ok = plugin.status in {"runtime", "scaffold_runtime"} and all(checks.values() or [True])
    return {"id": plugin.id, "version": plugin.version, "status": plugin.status,
            "ok": ok, "checks": checks, "capabilities": plugin.capabilities,
            "kind": plugin.kind, "permissions": plugin.permissions}


def allowed(plugin_id: str, scope: str, course: str | None = None) -> bool:
    from .plugin_policies import allows
    return allows(plugin_id, scope, course)


def _loopback_available() -> bool:
    import socket
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.bind(("127.0.0.1", 0))
        return True
    except OSError:
        return False
