"""The task and evidence stored in the upstream-compatible curriculum practice field."""
from __future__ import annotations

import re
from dataclasses import dataclass

CHECKPOINT_ANCHOR = "独立验收"
PRACTICE_FORMAT = "独立任务：<要完成的任务>；达标证据：<可核对的产出或判断依据>"
_PRACTICE = re.compile(r"独立任务[：:]\s*(.+?)[；;]\s*达标证据[：:]\s*(.+)", re.DOTALL)


@dataclass(frozen=True)
class Checkpoint:
    task: str
    evidence: str


def checkpoint_for(node: dict) -> Checkpoint | None:
    value = node.get("practice")
    if not isinstance(value, str):
        return None
    match = _PRACTICE.fullmatch(value.strip())
    if match and all(part.strip() for part in match.groups()):
        return Checkpoint(*(part.strip() for part in match.groups()))
    return None


def criteria_lines(value: str) -> list[str]:
    return list(dict.fromkeys(line.strip() for line in value.splitlines() if line.strip()))


def valid_question(item: object) -> bool:
    if not isinstance(item, dict) or item.get("kind") != "开放题":
        return False
    if not all(isinstance(item.get(key), str) and item[key].strip() for key in ("q", "answer", "criteria")):
        return False
    return len(criteria_lines(item["criteria"])) >= 2
