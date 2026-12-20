"""Independent assessment is an explicit property of a compiled lesson."""
from __future__ import annotations

import re
from dataclasses import dataclass

CHECKPOINT_ANCHOR = "独立验收"
_LONG_OPTION = re.compile(r"(?<![a-zA-Z0-9_-])--[A-Za-z][A-Za-z0-9_]*(?:-[A-Za-z0-9_]+)*")


def command_options(nodes: list[dict]) -> set[str]:
    return {option for node in nodes for key in ("title", "objective", "problem", "practice")
            for option in _LONG_OPTION.findall(str(node.get(key) or ""))}


@dataclass(frozen=True)
class Checkpoint:
    task: str
    evidence: str


def checkpoint_for(node: dict) -> Checkpoint | None:
    value = node.get("checkpoint")
    if isinstance(value, dict) and value.get("task") and value.get("evidence"):
        return Checkpoint(value["task"], value["evidence"])
    return None


def criteria_lines(value: str) -> list[str]:
    return list(dict.fromkeys(line.strip() for line in value.splitlines() if line.strip()))


def valid_question(item: object) -> bool:
    if not isinstance(item, dict) or item.get("kind") != "开放题":
        return False
    if not all(isinstance(item.get(key), str) and item[key].strip() for key in ("q", "answer", "criteria")):
        return False
    return len(criteria_lines(item["criteria"])) >= 2
