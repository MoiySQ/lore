"""Bounded language adapters for lesson code examples."""
from __future__ import annotations

import re

from . import embedded_python

SUPPORTED_LANGUAGES = ("python", "javascript", "typescript", "bash", "shell")


def run(language: str, code: str) -> str:
    normalized = language.strip().lower()
    if normalized in {"python", "py"}:
        return embedded_python.run(code)
    if normalized in {"javascript", "js", "typescript", "ts"}:
        return _run_javascript(code)
    if normalized in {"bash", "shell", "sh"}:
        return _run_shell(code)
    raise embedded_python.RunnerError("当前课件运行器支持 Python、JavaScript、TypeScript 和 Bash 基础示例")


def _run_javascript(code: str) -> str:
    if len(code) > 4000:
        raise embedded_python.RunnerError("代码最多 4000 字符")
    translated: list[str] = []
    for raw in code.splitlines():
        line = raw.strip().rstrip(";")
        if not line or line.startswith("//"):
            continue
        declaration = re.match(r"^(?:const|let|var)\s+([A-Za-z_]\w*)\s*=\s*(.+)$", line)
        if declaration:
            translated.append(f"{declaration.group(1)} = {declaration.group(2)}")
            continue
        output = re.match(r"^console\.log\((.*)\)$", line)
        if output:
            translated.append(f"print({output.group(1)})")
            continue
        raise embedded_python.RunnerError(
            "JavaScript/TypeScript 运行器仅支持变量声明和 console.log 基础示例"
        )
    return embedded_python.run("\n".join(translated))


def _run_shell(code: str) -> str:
    if len(code) > 4000:
        raise embedded_python.RunnerError("代码最多 4000 字符")
    output: list[str] = []
    for raw in code.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        match = re.match(r"^(?:echo|printf)\s+(['\"]?)(.*?)\1$", line)
        if not match:
            raise embedded_python.RunnerError(
                "Bash 运行器仅支持 echo 或 printf 文本输出，不执行系统命令"
            )
        output.append(match.group(2))
    return "\n".join(output)
