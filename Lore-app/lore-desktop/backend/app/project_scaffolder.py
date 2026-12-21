"""Create course projects from registered, bounded project templates."""
from __future__ import annotations

from html import escape
import json
import os
from pathlib import Path
import subprocess
import sys
import shutil
import threading
from typing import TYPE_CHECKING

from .plugin_contracts import ProjectArtifact

if TYPE_CHECKING:
    from .course_facts import EnvironmentSpec


_active_runs = 0
_active_runs_lock = threading.Lock()


def create(base: Path, root: Path, spec: EnvironmentSpec) -> Path:
    workspace = root / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    files: dict[str, tuple[str, str]] = {
        "README.md": ("report", f"# {spec.name}\n\n{spec.purpose}\n\n## 验收\n" +
                      "\n".join(f"- {item}" for item in spec.verify)),
    }
    entry = "README.md"
    if spec.kind == "web_lab":
        entry = "index.html"
        files[entry] = ("web_app", _web_page(spec))
        files["server.py"] = ("source", _WEB_SERVER)
    elif spec.kind == "python_runtime":
        entry = "main.py"
        files[entry] = ("source", f"# {spec.name}\nprint({spec.purpose!r})\n")
    elif spec.kind == "node_runtime":
        entry = "index.js"
        files[entry] = ("source", f"console.log({json.dumps(spec.purpose, ensure_ascii=False)});\n")
    elif spec.kind == "data_workspace":
        files["data.csv"] = ("dataset", "id,value,group\n1,12,A\n2,18,B\n3,24,A\n")
    artifacts = []
    for index, (name, (kind, content)) in enumerate(files.items(), 1):
        target = workspace / name
        if not target.exists():
            target.write_text(content, encoding="utf-8")
        artifacts.append(ProjectArtifact(
            id=f"{spec.id}.file-{index}", name=name, kind=kind,
            path=target.relative_to(base).as_posix(), produced_by=spec.project_plugin,
            verification=spec.verify, status="created",
        ))
    (root / "manifest.json").write_text(json.dumps({
        "schema": "lore.project.v1", "environment_id": spec.id,
        "plugin_id": spec.project_plugin, "provider_id": spec.plugin,
        "template": spec.template, "entry_path": (workspace / entry).relative_to(base).as_posix(),
        "artifacts": [artifact.model_dump(mode="json") for artifact in artifacts],
    }, ensure_ascii=False, indent=2), encoding="utf-8")
    return workspace / entry


def run(base: Path, root: Path, spec: EnvironmentSpec, command: list[str] | None = None) -> dict:
    """Run one allowlisted project command inside the generated workspace.

    This is deliberately opt-in through settings. The caller supplies only
    structured argv and the executable is selected from a small runtime list.
    """
    from .config import load_settings

    features = load_settings().get("features") or {}
    if not features.get("project_command_execution", False):
        raise RuntimeError("课程项目命令执行功能未开启，请先到设置中的实验功能开启")
    workspace = (root / "workspace").resolve()
    if not workspace.is_relative_to(base.resolve()):
        raise RuntimeError("课程项目工作区路径越界")
    argv = [str(item) for item in (command or _default_command(spec))]
    if len(argv) < 2 or argv[0] not in {"python", "python3", "node"}:
        raise RuntimeError("仅允许使用 Python 或 Node.js 运行课程项目")
    script = Path(argv[1])
    if script.is_absolute() or not script.name or ".." in script.parts or argv[1].startswith("-"):
        raise RuntimeError("命令参数包含不安全路径")
    script_path = (workspace / script).resolve()
    if not script_path.is_relative_to(workspace) or not script_path.is_file():
        raise RuntimeError("只能运行课程项目工作区内已存在的脚本")
    if argv[0] in {"python", "python3"} and script_path.suffix.lower() != ".py":
        raise RuntimeError("Python 运行器只能执行 .py 文件")
    if argv[0] == "node" and script_path.suffix.lower() not in {".js", ".mjs", ".cjs"}:
        raise RuntimeError("Node.js 运行器只能执行 JavaScript 文件")
    executable = sys.executable if argv[0] in {"python", "python3"} else "node"
    if argv[0] == "node" and not shutil.which(executable):
        raise RuntimeError("未找到 Node.js 运行时")
    limit = int(features.get("max_project_output_bytes", 20000))
    timeout = int(features.get("max_project_runtime_seconds", 300))
    max_active = int(features.get("max_active_project_processes", 1))
    global _active_runs
    with _active_runs_lock:
        if _active_runs >= max_active:
            raise RuntimeError("当前课程项目运行数已达到设置上限，请稍后重试")
        _active_runs += 1
    try:
        try:
            completed = subprocess.run(
                [executable, *argv[1:]],
                cwd=workspace,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=timeout,
                shell=False,
                env=_runtime_environment(),
            )
        except subprocess.TimeoutExpired as exc:
            return {"status": "failed", "timed_out": True, "stdout": _trim(exc.stdout, limit),
                    "stderr": "项目运行超过设置的时间上限", "exit_code": None}
    finally:
        with _active_runs_lock:
            _active_runs -= 1
    return {
        "status": "passed" if completed.returncode == 0 else "failed",
        "timed_out": False,
        "stdout": _trim(completed.stdout, limit),
        "stderr": _trim(completed.stderr, limit),
        "exit_code": completed.returncode,
    }


def _default_command(spec: EnvironmentSpec) -> list[str]:
    if spec.kind == "python_runtime":
        return ["python", "main.py"]
    if spec.kind == "node_runtime":
        return ["node", "index.js"]
    raise RuntimeError("该课程环境没有默认项目命令")


def _runtime_environment() -> dict[str, str]:
    allowed = {"PATH", "SystemRoot", "WINDIR", "TEMP", "TMP", "LANG", "LC_ALL"}
    return {key: value for key, value in os.environ.items() if key in allowed}


def _trim(value: str | bytes | None, limit: int) -> str:
    if value is None:
        return ""
    text = value.decode(errors="replace") if isinstance(value, bytes) else str(value)
    return text[:limit] + ("\n[输出已截断]" if len(text) > limit else "")


def _web_page(spec: EnvironmentSpec) -> str:
    tasks = "".join(f"<li>{escape(item)}</li>" for item in spec.verify)
    scenario = spec.template if spec.template != "workspace" else "web_request"
    return f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{escape(spec.name)}</title><style>
body{{font:16px system-ui,sans-serif;background:#f4f6f8;color:#192437;margin:0}}main{{max-width:850px;margin:40px auto;padding:24px}}
section{{background:white;border:1px solid #cbd5e1;padding:22px;border-radius:12px;margin:18px 0}}label{{display:block;margin:12px 0}}
input,select,button{{font:inherit;padding:9px;margin:4px;border:1px solid #94a3b8;border-radius:6px}}button{{background:#164e83;color:white;cursor:pointer}}pre{{white-space:pre-wrap;background:#e7edf3;padding:16px}}
</style></head><body><main><h1>{escape(spec.name)}</h1><p>{escape(spec.purpose)}</p>
<section><h2>请求与响应实验台</h2><p>使用靶场的独立测试数据，修改请求参数并观察本地服务响应。</p>
<label>请求方法 <select id="method"><option>GET</option><option>POST</option></select></label>
<label>资源 <select id="resource"><option>/items/1</option><option>/items/2</option><option>/admin</option></select></label>
<label>身份 <select id="role"><option>guest</option><option>learner</option><option>admin</option></select></label>
<label>提交内容 <input id="payload" placeholder="输入实验数据"></label>
<button id="send">执行模拟请求</button><pre id="response" aria-live="polite">等待操作</pre></section>
<section><h2>课程验收任务</h2><ul>{tasks}</ul></section></main>
<script>
const scenario = {json.dumps(scenario)};
const read = id => document.getElementById(id).value;
document.getElementById('send').addEventListener('click', async () => {{
  const method = read('method'), path = read('resource'), role = read('role'), payload = read('payload');
  const response = await fetch('/api/experiment?' + new URLSearchParams({{path, role, scenario}}), {{
    method, headers: {{'Content-Type': 'application/json'}},
    body: method === 'POST' ? JSON.stringify({{payload}}) : undefined
  }});
  document.getElementById('response').textContent = JSON.stringify({{scenario, request: {{method, path, role, payload}}, status: response.status, response: await response.json()}}, null, 2);
}});
</script></body></html>"""


_WEB_SERVER = '''"""Independent loopback teaching server with synthetic data."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
import json
import sys


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            data = Path(__file__).with_name("index.html").read_bytes()
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(data)
        else:
            self.experiment()

    def do_POST(self):
        self.experiment()

    def experiment(self):
        parsed = urlsplit(self.path)
        params = parse_qs(parsed.query)
        path = params.get("path", [""])[0]
        role = params.get("role", ["guest"])[0]
        if parsed.path != "/api/experiment" or path not in {"/items/1", "/items/2", "/admin"}:
            status, result = 404, {"error": "unknown resource"}
        elif path == "/admin" and role != "admin":
            status, result = 403, {"error": "access denied"}
        elif self.command == "POST":
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= 4096:
                status, result = 400, {"error": "invalid input size"}
            else:
                try:
                    payload = json.loads(self.rfile.read(size)).get("payload", "")
                    if not isinstance(payload, str) or not payload.strip():
                        raise ValueError("empty payload")
                    status, result = 201, {"content": payload, "message": "created"}
                except (ValueError, AttributeError):
                    status, result = 400, {"error": "invalid input"}
        else:
            status, result = 200, {"resource": path, "message": "read"}
        data = json.dumps(result, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(data)


ThreadingHTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
'''
