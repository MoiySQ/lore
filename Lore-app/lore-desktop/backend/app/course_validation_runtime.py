"""Internal course validation runtime.

This module is an application extension point. It is deliberately narrower
than a general-purpose sandbox. Actions are structured, bounded and executed
inside the course validation directory. The runtime never accepts shell
commands, executable paths, network targets or user credentials.
"""
from __future__ import annotations

import ast
from datetime import datetime, timezone
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sys
from typing import Any
from uuid import uuid4

from . import embedded_python
from .plugin_contracts import (
    ValidationAction,
    ValidationEvidence,
    ValidationPlan,
    ValidationRun,
)

MAX_OUTPUT_BYTES = 20_000
MAX_FILE_BYTES = 2_000_000
MAX_FILES = 200
RUNTIME_VERSION = "course-validation-runtime/1.1"


class CourseValidationError(RuntimeError):
    """A bounded, user-facing validation failure."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _clip(value: Any, limit: int = MAX_OUTPUT_BYTES) -> str:
    text = str(value or "")
    if len(text.encode("utf-8", "replace")) <= limit:
        return text
    raw = text.encode("utf-8", "replace")[:limit]
    return raw.decode("utf-8", "ignore") + "\n[Lore] output truncated"


def _redact(value: Any) -> str:
    text = _clip(value)
    patterns = (
        r"(?i)(api[_-]?key|access[_-]?token|secret|password)\s*[=:]\s*[^\s,;]+",
        r"(?i)bearer\s+[A-Za-z0-9._\-+/=]+",
        r"\bsk-[A-Za-z0-9_-]{6,}\b",
    )
    for pattern in patterns:
        text = re.sub(pattern, r"\1=[已脱敏]" if "api" in pattern.lower() else "[已脱敏]", text)
    return text


def _relative_path(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise CourseValidationError("验证动作需要工作区相对路径")
    normalized = value.replace("\\", "/").strip()
    path = PurePosixPath(normalized)
    if normalized.startswith("/") or path.is_absolute() or ".." in path.parts or ":" in normalized:
        raise CourseValidationError("验证路径必须是工作区内的相对路径")
    if not path.parts or any(part in {"", "."} for part in path.parts):
        raise CourseValidationError("验证路径格式无效")
    return str(path)


def _workspace_file(root: Path, value: Any) -> Path:
    relative = _relative_path(value)
    target = (root / relative).resolve()
    if not target.is_relative_to(root.resolve()):
        raise CourseValidationError("验证路径越界")
    return target


def _json_value(value: Any) -> Any:
    try:
        return json.loads(value) if isinstance(value, str) else value
    except json.JSONDecodeError as exc:
        raise CourseValidationError("JSON 验证值格式无效") from exc


def _action_from_spec(spec: Any, lesson_id: str) -> list[ValidationAction]:
    """Derive a plan only from compiler-approved structured lesson data."""
    task = getattr(getattr(spec, "activities", None), "apply", None)
    sample_code = str(getattr(task, "sample_code", "") or "").strip()
    if not sample_code:
        return []
    expected = _expected_stdout(task)
    # The embedded runner intentionally supports only a small, side-effect-free
    # subset of Python. Full project examples commonly contain imports, file
    # access and a command-line entry point. Those examples must still be
    # checked, but they cannot be executed by the embedded runner without
    # turning it into an unsafe general-purpose interpreter.
    action_kind = "python_check" if _supports_embedded_python(sample_code) else "python_syntax_check"
    return [
        ValidationAction(
            id=f"{lesson_id}-example",
            kind=action_kind,
            input={"code": sample_code},
            expected={"stdout": expected} if action_kind == "python_check" else {},
            timeout_seconds=10,
        )
    ]


def _expected_stdout(task: Any) -> str:
    """Extract the single comparable stdout value for a coding task.

    Coding tasks declare their expected result as one output field whose value
    is the complete standard output of ``sample_code``. Older payloads may
    still carry several output fields (for example ``output_text`` and
    ``exit_code``); prefer a stdout-like field so validation checks what was
    actually executed instead of comparing against a formatted summary.
    """
    outputs = getattr(task, "outputs", None)
    if isinstance(outputs, list) and outputs:
        def field(item: Any, key: str) -> Any:
            if isinstance(item, dict):
                return item.get(key)
            return getattr(item, key, None)

        if len(outputs) == 1:
            value = field(outputs[0], "value")
            if value is not None:
                return str(value).strip()
        for item in outputs:
            name = str(field(item, "name") or "").strip().casefold()
            if (name in {"stdout", "output_text", "output", "text", "输出", "标准输出", "结果", "result"}
                    or "stdout" in name or "输出" in name):
                value = field(item, "value")
                if value is not None:
                    return str(value).strip()
    return str(getattr(task, "expected", "") or "").strip()


def _supports_embedded_python(code: str) -> bool:
    """Return whether the bounded interpreter can execute the complete sample."""
    try:
        embedded_python.run(code)
    except (SyntaxError, embedded_python.RunnerError):
        return False
    return True


def _validate_python_syntax(code: str) -> ast.Module:
    if len(code) > 6000:
        raise CourseValidationError("Python 示例代码超过长度限制")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        line = f"（第 {exc.lineno} 行）" if exc.lineno else ""
        raise CourseValidationError(f"Python 示例语法错误{line}") from exc
    if sum(1 for _ in ast.walk(tree)) > 1500:
        raise CourseValidationError("Python 示例代码过于复杂")
    return tree


def plan_for_spec(course: str, lesson_id: str, spec: Any, *, source: str = "lesson_generation") -> ValidationPlan:
    """Build the first-party validation plan for a compiled lesson proposal."""
    actions = _action_from_spec(spec, lesson_id)
    return ValidationPlan(
        id=f"{lesson_id}-{uuid4().hex[:12]}",
        course=course,
        lesson_id=lesson_id,
        workspace_kind="course_lesson",
        actions=actions,
        source=source,  # type: ignore[arg-type]
    )


def _validation_root(base: Path, run_id: str) -> Path:
    root = (base / ".lore" / "validation-runs" / run_id).resolve()
    if not root.is_relative_to(base.resolve()):
        raise CourseValidationError("验证目录越界")
    return root


def _write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{os.getpid()}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(temporary, path)


def _match_text(actual: str, expected: str) -> bool:
    return actual.strip().replace("\r\n", "\n") == expected.strip().replace("\r\n", "\n")


def _run_action(action: ValidationAction, workspace: Path) -> ValidationEvidence:
    started = _now()
    stdout = ""
    stderr = ""
    observations: dict[str, Any] = {}
    files: list[str] = []
    status: str = "failed"
    error: str | None = None
    try:
        if action.kind == "python_check":
            code = action.input.get("code")
            if not isinstance(code, str) or not code.strip():
                raise CourseValidationError("Python 验证缺少代码")
            stdout = embedded_python.run(code)
            expected = action.expected.get("stdout")
            if expected is not None and not _match_text(stdout, str(expected)):
                status = "failed"
                error = (
                    f"示例输出与课件预期不一致（实际：{_clip(stdout, 160)!r}；"
                    f"期望：{_clip(str(expected), 160)!r}）"
                )
            else:
                status = "passed"
            observations = {"language": "python", "checked_output": expected is not None}
        elif action.kind == "python_syntax_check":
            code = action.input.get("code")
            if not isinstance(code, str) or not code.strip():
                raise CourseValidationError("Python 语法验证缺少代码")
            tree = _validate_python_syntax(code)
            status = "passed"
            observations = {
                "language": "python",
                "execution_mode": "syntax_only",
                "ast_nodes": sum(1 for _ in ast.walk(tree)),
                "reason": "完整项目示例超出课件内嵌运行器的受控语法范围",
            }
        elif action.kind == "file_exists":
            target = _workspace_file(workspace, action.input.get("path"))
            exists = target.is_file()
            status = "passed" if exists else "failed"
            observations = {"path": _relative_path(action.input.get("path")), "exists": exists}
            if not exists:
                error = "目标文件不存在"
        elif action.kind == "text_match":
            target = _workspace_file(workspace, action.input.get("path"))
            if not target.is_file():
                raise CourseValidationError("目标文件不存在")
            if target.stat().st_size > MAX_FILE_BYTES:
                raise CourseValidationError("目标文件超过验证大小限制")
            text = target.read_text(encoding="utf-8")
            needle = str(action.expected.get("text", ""))
            status = "passed" if needle and needle in text else "failed"
            observations = {"path": _relative_path(action.input.get("path")), "matched": status == "passed"}
            if status == "failed":
                error = "文件内容未找到预期文本"
        elif action.kind == "json_match":
            target = _workspace_file(workspace, action.input.get("path"))
            if not target.is_file():
                raise CourseValidationError("目标文件不存在")
            if target.stat().st_size > MAX_FILE_BYTES:
                raise CourseValidationError("目标文件超过验证大小限制")
            actual = json.loads(target.read_text(encoding="utf-8"))
            expected = _json_value(action.expected.get("value"))
            status = "passed" if actual == expected else "failed"
            observations = {"path": _relative_path(action.input.get("path")), "matched": status == "passed"}
            if status == "failed":
                error = "JSON 内容与预期不一致"
        elif action.kind == "artifact_check":
            target = _workspace_file(workspace, action.input.get("path"))
            if not target.is_file():
                raise CourseValidationError("产物不存在")
            if target.stat().st_size > MAX_FILE_BYTES:
                raise CourseValidationError("产物超过验证大小限制")
            status = "passed"
            files = [_relative_path(action.input.get("path"))]
            observations = {"bytes": target.stat().st_size}
        else:
            raise CourseValidationError("不支持的验证动作")
    except embedded_python.RunnerError as exc:
        status = "failed"
        error = str(exc)
        stderr = str(exc)
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        status = "failed"
        error = "验证文件无法读取"
        stderr = str(exc)
    except CourseValidationError as exc:
        status = "blocked"
        error = str(exc)
        stderr = str(exc)
    finished = _now()
    return ValidationEvidence(
        action_id=action.id,
        status=status,  # type: ignore[arg-type]
        stdout=_redact(stdout),
        stderr=_redact(stderr),
        files=files,
        observations=observations,
        error=_redact(error) if error else None,
        started_at=started,
        finished_at=finished,
    )


def run_plan(base: Path, plan: ValidationPlan, *, run_id: str | None = None) -> ValidationRun:
    """Execute and persist one validation run."""
    run_id = run_id or f"{plan.lesson_id}-{uuid4().hex[:12]}"
    root = _validation_root(base, run_id)
    workspace = root / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    started = _now()
    _write_json(root / "plan.json", plan.model_dump(mode="json"))
    evidence: list[ValidationEvidence] = []
    for action in plan.actions[:32]:
        item = _run_action(action, workspace)
        evidence.append(item)
        _write_json(root / "evidence" / f"{action.id}.json", item.model_dump(mode="json"))
    action_by_id = {action.id: action for action in plan.actions}
    static_checks = [
        item for item in evidence
        if action_by_id.get(item.action_id, None)
        and action_by_id[item.action_id].kind == "python_syntax_check"
    ]
    if not evidence:
        status = "unverified"
        execution_status = "skipped"
    elif all(item.status == "passed" for item in evidence):
        status = "passed"
        if len(static_checks) == len(evidence):
            execution_status = "skipped"
        elif static_checks:
            execution_status = "partial"
        else:
            execution_status = "passed"
    elif any(item.status == "blocked" for item in evidence):
        status = "blocked"
        execution_status = "failed"
    elif any(item.status == "failed" for item in evidence):
        status = "failed"
        execution_status = "failed"
    else:
        status = "partial"
        execution_status = "partial"
    result = ValidationRun(
        id=run_id,
        plan_id=plan.id,
        lesson_id=plan.lesson_id,
        status=status,  # type: ignore[arg-type]
        execution_status=execution_status,  # type: ignore[arg-type]
        evidence=evidence,
        workspace_relative_path=str(root.relative_to(base.resolve())).replace("\\", "/"),
        runtime_version=RUNTIME_VERSION,
        started_at=started,
        finished_at=_now(),
    )
    _write_json(root / "result.json", result.model_dump(mode="json"))
    return result


def load_run(base: Path, run_id: str) -> ValidationRun | None:
    try:
        root = _validation_root(base, run_id)
        return ValidationRun.model_validate_json((root / "result.json").read_bytes())
    except (OSError, ValueError):
        return None


def list_runs(base: Path, lesson_id: str | None = None) -> list[ValidationRun]:
    root = base / ".lore" / "validation-runs"
    if not root.is_dir():
        return []
    result = []
    for item in sorted(root.iterdir(), key=lambda path: path.stat().st_mtime, reverse=True):
        run = load_run(base, item.name)
        if run and (lesson_id is None or run.lesson_id == lesson_id):
            result.append(run)
    return result


def latest_summary(base: Path) -> dict[str, Any]:
    runs = list_runs(base)
    if not runs:
        return {"status": "unverified", "execution_status": "skipped", "runs": 0}
    latest = runs[0]
    return {
        "status": latest.status,
        "execution_status": latest.execution_status,
        "runs": len(runs),
        "passed_actions": sum(item.status == "passed" for item in latest.evidence),
        "failed_actions": sum(item.status in {"failed", "blocked"} for item in latest.evidence),
        "last_run_at": latest.finished_at,
    }


def cleanup_runs(base: Path, *, keep: int = 10) -> None:
    root = base / ".lore" / "validation-runs"
    if not root.is_dir():
        return
    runs = sorted((path for path in root.iterdir() if path.is_dir()),
                  key=lambda path: path.stat().st_mtime, reverse=True)
    for path in runs[keep:]:
        shutil.rmtree(path, ignore_errors=True)


def validate_lesson_spec(base: Path, course: str, lesson_id: str, spec: Any,
                         *, source: str = "lesson_generation") -> ValidationRun:
    plan = plan_for_spec(course, lesson_id, spec, source=source)
    result = run_plan(base, plan)
    cleanup_runs(base)
    return result
