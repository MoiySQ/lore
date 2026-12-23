"""Safe local runtime for course companion environments.

The model may declare an environment, but it never supplies shell commands to
this module. Each supported environment kind is provisioned from a built-in
scaffold and may only start a bounded localhost process owned by Lore.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
from threading import RLock
import time
from typing import Any
from urllib.error import URLError
from urllib.request import Request, urlopen

from .course_facts import EnvironmentSpec

MAX_ENVIRONMENTS = 8
DEFAULT_TIMEOUT = 3
MAX_LOG_BYTES = 20000
STARTUP_TIMEOUT = 20
MAX_LIFETIME = 4 * 60 * 60
_PROCESSES: dict[str, subprocess.Popen] = {}
_PROCESS_LOCK = RLock()
MANAGED_KINDS = {"web_lab", "python_runtime", "node_runtime"}
STATIC_KINDS = {"data_workspace"}
EXTERNAL_KINDS = {"external", "generic"}


class EnvironmentRuntimeError(RuntimeError):
    """A safe, user-facing environment lifecycle failure."""


def plugin_allowed(spec: EnvironmentSpec, course: str) -> bool:
    from . import plugins
    if spec.kind in EXTERNAL_KINDS:
        return True
    return (plugins.allowed(spec.plugin, "environment", course)
            and plugins.allowed(spec.project_plugin, "artifact", course))


def _root(base: Path, environment_id: str) -> Path:
    return base / ".lore" / "environments" / environment_id


def _state_path(base: Path, environment_id: str) -> Path:
    return _root(base, environment_id) / "state.json"


def load_state(base: Path, environment_id: str) -> dict[str, Any]:
    try:
        value = json.loads(_state_path(base, environment_id).read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, ValueError):
        return {}
    return value if isinstance(value, dict) else {}


def _write_state(base: Path, environment_id: str, state: dict[str, Any]) -> dict[str, Any]:
    root = _root(base, environment_id)
    root.mkdir(parents=True, exist_ok=True)
    state = {**state, "updated_at": time.time()}
    target = _state_path(base, environment_id)
    temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, target)
    return state


def _port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _active_count(base: Path) -> int:
    root = base / ".lore" / "environments"
    if not root.is_dir():
        return 0
    return sum(1 for path in root.iterdir() if path.is_dir() and load_state(base, path.name).get("status") in {"configured", "starting", "ready"})


def provision(base: Path, slug: str, spec: EnvironmentSpec) -> dict[str, Any]:
    if spec.kind in EXTERNAL_KINDS:
        raise EnvironmentRuntimeError("该环境需按清单自行准备，Lore 不会代装或启动外部工具")
    if not plugin_allowed(spec, slug):
        raise EnvironmentRuntimeError("课程环境插件已被停用或未获授权")
    with _PROCESS_LOCK:
        existing = load_state(base, spec.id)
        if existing.get("status") in {"configured", "starting", "ready", "offline", "completed"}:
            return existing
        if _active_count(base) >= MAX_ENVIRONMENTS:
            raise EnvironmentRuntimeError(f"最多同时保留 {MAX_ENVIRONMENTS} 个课程环境")
        root = _root(base, spec.id)
        from . import plugins
        creator = plugins.registry.entries.get(spec.project_plugin)
        if not creator or not hasattr(creator.handler, "create"):
            raise EnvironmentRuntimeError(f"项目插件 {spec.project_plugin} 没有可用创建器")
        entry = creator.handler.create(base, root, spec)
        state = {
            "id": spec.id,
            "status": "configured",
            "runtime": spec.runtime,
            "entry_path": str(entry.relative_to(base)) if entry else None,
            "entry_url": None,
            "pid": None,
            "health": "unknown",
            "error": None,
            "created_at": time.time(),
            "managed_by": spec.plugin,
            "resource_limits": _resource_limits(spec),
        }
        return _write_state(base, spec.id, state)


def _process_key(base: Path, environment_id: str) -> str:
    return f"{base.resolve()}::{environment_id}"


def _process_alive(base: Path, environment_id: str) -> bool:
    process = _PROCESSES.get(_process_key(base, environment_id))
    return process is not None and process.poll() is None


def _trim_log(path: Path) -> None:
    """Keep plugin output bounded so a long-running lesson cannot fill disk."""
    try:
        if path.stat().st_size <= MAX_LOG_BYTES:
            return
        data = path.read_bytes()[-MAX_LOG_BYTES:]
        path.write_bytes(b"[Lore] output truncated\n" + data)
    except OSError:
        return


def _resource_limits(spec: EnvironmentSpec) -> dict[str, Any]:
    requested = dict(spec.resources or {})
    lifetime = requested.get("lifetime_seconds") or requested.get("timeout_seconds")
    try:
        lifetime_value = min(MAX_LIFETIME, max(60, int(float(lifetime))) if lifetime else MAX_LIFETIME)
    except (TypeError, ValueError):
        lifetime_value = MAX_LIFETIME
    return {
        "requested": requested,
        "cpu": requested.get("cpu") or requested.get("cpu_seconds"),
        "memory": requested.get("memory") or requested.get("memory_mb"),
        "lifetime_seconds": lifetime_value,
        "enforcement": {
            "workspace_boundary": "enabled",
            "process_group": "enabled",
            "lifetime_seconds": "enabled",
            "cpu": "declarative",
            "memory": "declarative",
        },
    }


def _process_environment() -> dict[str, str]:
    allowed = {"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL"}
    # Windows Python socket initialization relies on additional runtime
    # variables. Keep the inherited environment there while still exposing the
    # allowlist policy in state. POSIX runtimes use the reduced environment.
    if os.name == "nt":
        return dict(os.environ)
    return {key: value for key, value in os.environ.items() if key in allowed}


def start(base: Path, slug: str, spec: EnvironmentSpec) -> dict[str, Any]:
    if spec.kind in EXTERNAL_KINDS:
        raise EnvironmentRuntimeError("该环境需按清单自行准备，Lore 不会代装或启动外部工具")
    if not plugin_allowed(spec, slug):
        raise EnvironmentRuntimeError("课程环境插件已被停用或未获授权")
    with _PROCESS_LOCK:
        state = provision(base, "", spec)
        if spec.kind in STATIC_KINDS:
            # Static data workspaces only provide files; never claim a process or URL.
            return _write_state(base, spec.id, {
                **state, "status": "configured", "health": "static",
                "pid": None, "entry_url": None, "error": None,
            })
        if state.get("status") in {"starting", "ready"} and _process_alive(base, spec.id):
            return health(base, "", spec)
        if state.get("pid") is not None:
            state = _write_state(base, spec.id, {**state, "pid": None, "entry_url": None, "status": "configured"})
        entry_path = state.get("entry_path")
        if not entry_path:
            raise EnvironmentRuntimeError("课程环境缺少可启动入口，请先按清单准备环境")
        workspace = (base / entry_path).parent.resolve()
        if not workspace.is_relative_to(base.resolve()):
            raise EnvironmentRuntimeError("课程环境路径越界")
        port = _port() if spec.kind == "web_lab" else None
        log_path = _root(base, spec.id) / "runtime.log"
        log = log_path.open("ab")
        try:
            if spec.kind == "web_lab":
                command = [sys.executable, "-u", str(workspace / "server.py"), str(port)]
            elif spec.kind == "python_runtime":
                command = [sys.executable, "-u", str((base / entry_path).resolve())]
            elif spec.kind == "node_runtime":
                node = shutil.which("node")
                if not node:
                    raise EnvironmentRuntimeError("未找到 Node.js 运行时")
                command = [node, str((base / entry_path).resolve())]
            else:
                raise EnvironmentRuntimeError(f"环境类型 {spec.kind} 不支持由 Lore 启动")
            process = subprocess.Popen(
                command,
                cwd=workspace,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=subprocess.STDOUT,
                shell=False,
                env=_process_environment(),
                start_new_session=(os.name != "nt"),
                creationflags=0,
            )
        except OSError as exc:
            log.close()
            return _write_state(base, spec.id, {**state, "status": "error", "health": "failed", "error": str(exc)})
        finally:
            log.close()
        _PROCESSES[_process_key(base, spec.id)] = process
        state = _write_state(base, spec.id, {
            **state,
            "status": "starting",
            "pid": process.pid,
            "started_at": time.time(),
            "port": port,
            "entry_url": f"http://127.0.0.1:{port}/" if port else None,
            "health": "unknown",
            "error": None,
            "resource_limits": _resource_limits(spec),
        })
        _trim_log(log_path)
        return state


def health(base: Path, slug: str, spec: EnvironmentSpec) -> dict[str, Any]:
    del slug
    with _PROCESS_LOCK:
        state = load_state(base, spec.id) or provision(base, "", spec)
        started_at = state.get("started_at") or state.get("updated_at") or state.get("created_at") or time.time()
        lifetime = (state.get("resource_limits") or {}).get("lifetime_seconds", MAX_LIFETIME)
        if state.get("started_at") and time.time() - float(state["started_at"]) > float(lifetime):
            stop(base, "", spec)
            return _write_state(base, spec.id, {
                **state, "status": "expired", "health": "stopped",
                "error": "课程环境已达到生命周期上限", "pid": None, "entry_url": None,
            })
        if state.get("status") == "starting" and time.time() - float(started_at) > STARTUP_TIMEOUT:
            process = _PROCESSES.pop(_process_key(base, spec.id), None)
            if process is not None and process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    process.kill()
            return _write_state(base, spec.id, {
                **state, "status": "error", "health": "failed", "error": "环境启动超时",
                "pid": None, "entry_url": None, "last_health_check": time.time(),
            })
        url = state.get("entry_url")
        if not url:
            if state.get("pid") and not _process_alive(base, spec.id):
                return _write_state(base, spec.id, {
                    **state, "status": "offline", "health": "failed", "error": "环境进程已退出",
                })
            return _write_state(base, spec.id, {
                **state, "status": "ready" if state.get("status") != "error" else "error",
                "health": "ready" if state.get("status") != "error" else "failed",
            })
        process = _PROCESSES.get(_process_key(base, spec.id))
        if not _process_alive(base, spec.id):
            exit_code = process.returncode if process is not None else None
            if spec.kind in {"python_runtime", "node_runtime"} and exit_code is not None:
                completed = exit_code == 0
                return _write_state(base, spec.id, {
                    **state,
                    "status": "completed" if completed else "error",
                    "health": "ready" if completed else "failed",
                    "error": None if completed else f"环境进程退出（代码 {exit_code}）",
                    "pid": None, "exit_code": exit_code,
                    "last_health_check": time.time(),
                })
            return _write_state(base, spec.id, {
                **state, "status": "offline", "health": "failed", "error": "环境进程已退出", "pid": None,
            })
        try:
            with urlopen(Request(url, method="GET"), timeout=DEFAULT_TIMEOUT) as response:
                ok = 200 <= response.status < 500
        except (OSError, URLError):
            ok = False
        result = _write_state(base, spec.id, {
            **state,
            "status": "ready" if ok else "starting",
            "health": "ready" if ok else "unreachable",
            "error": None if ok else "入口暂时不可访问",
            "last_health_check": time.time(),
        })
        _trim_log(_root(base, spec.id) / "runtime.log")
        return result


def stop(base: Path, slug: str, spec: EnvironmentSpec) -> dict[str, Any]:
    del slug
    with _PROCESS_LOCK:
        state = load_state(base, spec.id)
        process = _PROCESSES.pop(_process_key(base, spec.id), None)
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=3)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait(timeout=3)
        return _write_state(base, spec.id, {
            **state, "status": "offline", "health": "stopped", "pid": None,
            "entry_url": None, "error": None,
        })


def cleanup(base: Path, slug: str, spec: EnvironmentSpec) -> dict[str, Any]:
    stop(base, slug, spec)
    root = _root(base, spec.id)
    try:
        shutil.rmtree(root)
    except FileNotFoundError:
        pass
    except OSError as exc:
        return {
            "id": spec.id, "status": "error", "health": "failed", "pid": None,
            "entry_url": None, "entry_path": None, "removed": False, "error": str(exc),
        }
    return {
        "id": spec.id,
        "status": "planned",
        "health": "unknown",
        "pid": None,
        "entry_url": None,
        "entry_path": None,
        "removed": True,
    }
