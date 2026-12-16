"""Read a single lesson quiz using the generator's file naming convention."""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from . import curriculum_store as cs
from .lesson_paths import lesson_rel

QUIZ_NAME = re.compile(r"\d+-(.+)\.quiz\.json")


def find_quiz_file(base: Path, node_id: str, index: int) -> Path | None:
    path = base / lesson_rel(index, node_id, "quiz.json")
    if path.is_file():
        return path
    candidates = []
    for candidate in path.parent.glob("*.quiz.json"):
        match = QUIZ_NAME.fullmatch(candidate.name)
        if match and match[1] == node_id and candidate.is_file():
            candidates.append(candidate)
    if len(candidates) > 1:
        raise HTTPException(409, f"课时 {node_id} 存在多个旧题库，请先确认使用的文件。")
    return candidates[0] if candidates else None


def read_quiz_file(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def quiz_items(slug: str, node_id: str, index: int, *, include_ids: bool = True) -> list[dict[str, Any]]:
    path = find_quiz_file(cs.subject_dir(slug), node_id, index)
    return items_at(path, include_ids=include_ids) if path else []


def items_at(path: Path, *, include_ids: bool = True) -> list[dict[str, Any]]:
    try:
        data = read_quiz_file(path)
    except (OSError, ValueError) as exc:
        raise HTTPException(500, f"题目文件解析失败：{path.name}（{exc}）") from None

    items = []
    for anchor, questions in data.items():
        if isinstance(questions, list):
            for number, question in enumerate(questions):
                if isinstance(question, dict):
                    item = {"anchor": anchor, **question}
                    if include_ids:
                        item["id"] = f"{anchor}#{number}"
                    items.append(item)
    return items
