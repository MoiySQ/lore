"""Shared paths for generated lesson files."""
from __future__ import annotations


def lesson_rel(index: int, node_id: str, ext: str) -> str:
    """与上游 lessonfile.lesson_name 同规：序号 4 位零填充。"""
    return f"lessons/{int(index):04d}-{node_id}.{ext}"


def _seq(index: int) -> str:
    """课件编号（4 位零填充），与 lesson_rel / lab 目录同源。"""
    return f"{int(index):04d}"


def lab_rel(index: int, name: str = "README.md") -> str:
    """实操/实验的 lab 任务相对路径：`lab/<NNNN>-stage/<name>`。

    序号与课件同源（lessons/0002-… → lab/0002-stage/…）；`check_lesson` 的
    `check_lab_artifacts` 按 `<科目>/lab/<本课编号>-*/` 判任务文件、`lab/solutions/`
    判参考解，这里沿用既有 fixture 路径，不另造命名。
    """
    return f"lab/{_seq(index)}-stage/{name}"


def lab_solution_rel(index: int, name: str = "README.md") -> str:
    """实操/实验的参考解相对路径：`lab/solutions/<NNNN>-stage/<name>`（与任务分开放）。"""
    return f"lab/solutions/{_seq(index)}-stage/{name}"


def lab_entry_link(index: int) -> str:
    """课件内容文件里指向 lab 入口的相对链接（从 lessons/ 出发）。"""
    return f"../lab/{_seq(index)}-stage/README.md"
