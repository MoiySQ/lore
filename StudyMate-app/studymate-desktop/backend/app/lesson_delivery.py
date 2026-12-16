"""Validate and promote files delivered by lesson production roles."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from . import roles
from .lesson_visuals import render_flows


def _missing_delivery_files(files: list[dict[str, str]], required: tuple[str, ...]) -> list[str]:
    present = {item["path"] for item in files if item["content"].strip()}
    return [path for path in required if path not in present]


async def _write_and_promote(
    stage_dir: Path,
    base: Path,
    envelope: dict[str, Any],
    required: tuple[str, ...] = (),
) -> list[str] | None:
    """把交付逐字落盘并搬正式位；缺必需产物则**不搬任何文件**（避免杂散文件污染科目目录）。

    过去先 promote 全部文件再让调用方校验期望产物：路径写错时杂散文件已落入科目
    目录，污染 lessons/*.md 计数，把按大纲顺序产课的顺序门永久卡死。这里在写盘前
    先校验 required 齐全，不齐直接返回 None（信封解析失败同样返回 None，由调用方
    用交付摘要报错）。
    """
    try:
        files = roles.envelope_files(envelope)
    except ValueError:
        return None
    if not files:
        return None
    if _missing_delivery_files(files, required):
        return None
    for item in files:
        if item["path"].startswith("lessons/") and item["path"].endswith(".md"):
            item["content"] = render_flows(item["content"])
    roles.write_deliver(stage_dir, files)
    return roles.promote_deliver(stage_dir, base, files)


def _delivered_digest(envelope: dict[str, Any]) -> str:
    """交付摘要（报错诊断用）：实际交付的路径 + report 头部。

    没有它，「交付里没有课件内容文件」这句报错无法区分是模型漏了 files、
    还是路径写错——两种修法完全不同。
    """
    files = envelope.get("files")
    if not isinstance(files, list):
        where = f"files 不是数组（{type(files).__name__}）"
    else:
        where = "、".join(
            str(item.get("path") or "?") for item in files if isinstance(item, dict)
        ) or "files 为空"
    report = str(envelope.get("report") or "").strip()
    digest = f"实际交付：{where[:200]}"
    return f"{digest}；report：{report[:150]}" if report else digest
