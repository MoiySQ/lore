"""Lore 原生课程校验。

课程事实、发布产物和运行时都使用这一层。它不启动外部进程，也不把
内存中的课程重新序列化为另一种中间格式，避免阶段之间发生字段漂移。
"""
from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from markdown_it import MarkdownIt
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .course_facts import CourseFacts
from . import course_authenticity
from .lesson_paths import lesson_rel


class ValidationProblem(BaseModel):
    model_config = ConfigDict(extra="forbid")
    path: str = "course"
    message: str
    line: str = ""
    owner: str = "Lore课程校验器"
    blocking: bool = True


class QuizChoice(BaseModel):
    model_config = ConfigDict(extra="allow")
    q: str = Field(min_length=1)
    opts: list[str] = Field(min_length=2, max_length=5)
    ans: int = Field(ge=0, strict=True)

    @model_validator(mode="after")
    def validate_choice(self):
        if self.ans >= len(self.opts):
            raise ValueError("正确答案下标越界")
        normalized = [" ".join(item.split()).casefold() for item in self.opts]
        if len(normalized) != len(set(normalized)):
            raise ValueError("选择题选项重复")
        return self


class QuizOpen(BaseModel):
    model_config = ConfigDict(extra="allow")
    kind: str = Field(min_length=1)
    q: str = Field(min_length=1)


_MARKDOWN = MarkdownIt("commonmark")
_ANCHOR_RE = re.compile(r"::: quiz [^\n]*锚点：(?P<anchor>.+?)\s*$")


def _problem(message: str, path: str = "course", line: str = "") -> dict[str, str]:
    return ValidationProblem(path=path, message=message, line=line).model_dump()


def validate_curriculum(data: dict[str, Any]) -> list[dict[str, str]]:
    """验证公开课程图契约及其图结构。"""
    problems: list[dict[str, str]] = []
    nodes = data.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        return [_problem("nodes 必须是非空数组", "nodes")]
    ids: list[str] = []
    for index, node in enumerate(nodes, 1):
        path = f"nodes[{index - 1}]"
        if not isinstance(node, dict):
            problems.append(_problem("节点必须是对象", path))
            continue
        node_id = node.get("id")
        if not isinstance(node_id, str) or not re.fullmatch(r"[a-z0-9]+([.-][a-z0-9]+)*", node_id):
            problems.append(_problem(f"节点 id 非法：{node_id!r}", f"{path}.id"))
            continue
        if node_id in ids:
            problems.append(_problem(f"节点 id 重复：{node_id}", f"{path}.id"))
        ids.append(node_id)
        for required in ("title", "objective", "prerequisites", "status", "kind"):
            if required not in node:
                problems.append(_problem(f"节点 {node_id} 缺少 {required}", f"{path}.{required}"))
        if node.get("kind") not in {"概念", "实操", "实验"}:
            problems.append(_problem(f"节点 {node_id} 的 kind 非法：{node.get('kind')!r}", f"{path}.kind"))
        if node.get("status") not in {"未开始", "学习中", "已学完"}:
            problems.append(_problem(f"节点 {node_id} 的 status 非法：{node.get('status')!r}", f"{path}.status"))
        prerequisites = node.get("prerequisites") or []
        if not isinstance(prerequisites, list):
            problems.append(_problem(f"节点 {node_id} 的 prerequisites 必须是数组", f"{path}.prerequisites"))
    known = set(ids)
    edges = data.get("edges")
    if not isinstance(edges, list):
        problems.append(_problem("edges 必须是数组", "edges"))
    else:
        for index, edge in enumerate(edges):
            path = f"edges[{index}]"
            if not isinstance(edge, dict):
                problems.append(_problem("边必须是对象", path))
                continue
            if edge.get("from") not in known or edge.get("to") not in known:
                problems.append(_problem(f"边引用不存在的节点：{edge.get('from')} → {edge.get('to')}", path))
    for node in nodes:
        if not isinstance(node, dict) or node.get("id") not in known:
            continue
        node_id = node["id"]
        for prerequisite in node.get("prerequisites") or []:
            if prerequisite not in known:
                problems.append(_problem(f"{node_id} 前置节点不存在：{prerequisite}", f"nodes[{node_id}].prerequisites"))
    # DFS over prerequisites catches cycles before a lesson can be published.
    graph = {
        node["id"]: [item for item in node.get("prerequisites") or [] if item in known]
        for node in nodes if isinstance(node, dict) and node.get("id") in known
    }
    visiting: set[str] = set()
    visited: set[str] = set()

    def visit(node_id: str) -> None:
        if node_id in visiting:
            problems.append(_problem(f"课程先修关系存在环：{node_id}", "nodes"))
            return
        if node_id in visited:
            return
        visiting.add(node_id)
        for parent in graph.get(node_id, []):
            visit(parent)
        visiting.remove(node_id)
        visited.add(node_id)

    for node_id in graph:
        visit(node_id)
    return problems


def validate_quiz_file(path: Path, expected_anchors: set[str] | None = None) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, json.JSONDecodeError) as exc:
        return [_problem(f"题库无法解析：{exc}", str(path))]
    if not isinstance(data, dict):
        return [_problem("题库顶层必须是对象", str(path))]
    seen_anchors: set[str] = set()
    for anchor, items in data.items():
        if not isinstance(anchor, str) or not anchor.strip():
            problems.append(_problem("题库锚点不能为空", str(path)))
            continue
        if anchor in seen_anchors:
            problems.append(_problem(f"题库锚点重复：{anchor}", str(path)))
        seen_anchors.add(anchor)
        if not isinstance(items, list) or not items:
            problems.append(_problem(f"题库锚点没有题目：{anchor}", str(path)))
            continue
        for index, item in enumerate(items):
            try:
                if isinstance(item, dict) and "opts" in item:
                    QuizChoice.model_validate(item)
                else:
                    QuizOpen.model_validate(item)
            except ValidationError as exc:
                problems.append(_problem(f"{anchor} 第 {index + 1} 题无效：{exc.errors()[0]['msg']}", str(path)))
    if expected_anchors is not None:
        missing = expected_anchors - seen_anchors
        extra = seen_anchors - expected_anchors
        for anchor in sorted(missing):
            problems.append(_problem(f"缺少题库锚点：{anchor}", str(path)))
        for anchor in sorted(extra):
            problems.append(_problem(f"存在孤立题库锚点：{anchor}", str(path)))
    return problems


def validate_lesson(path: Path, quiz_path: Path | None = None, *, expected_facts: dict[str, Any] | None = None) -> list[dict[str, str]]:
    problems: list[dict[str, str]] = []
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        return [_problem(f"课时无法读取：{exc}", str(path))]
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        problems.append(_problem("课时缺少 front matter", str(path), "1"))
        return problems
    try:
        import yaml
        end = next(i for i in range(1, len(lines)) if lines[i].strip() in {"---", "..."})
        front = yaml.safe_load("\n".join(lines[1:end]))
    except (StopIteration, yaml.YAMLError) as exc:
        problems.append(_problem(f"front matter 无效：{exc}", str(path)))
        return problems
    if not isinstance(front, dict):
        problems.append(_problem("front matter 必须是对象", str(path)))
    elif expected_facts:
        for field in ("title", "goal"):
            if field in expected_facts and str(front.get(field, "")).strip() != str(expected_facts[field]).strip():
                problems.append(_problem(f"front matter {field} 与课程事实不一致", str(path)))
    anchors: set[str] = set()
    for match in _ANCHOR_RE.finditer(text):
        anchors.add(match.group("anchor").strip())
    for token in _MARKDOWN.parse("\n".join(lines[end + 1:]) if isinstance(front, dict) else text):
        if token.type == "html_block" and token.content.lstrip().startswith("<a"):
            problems.append(_problem("课时正文不允许导航 HTML", str(path)))
    if quiz_path is None:
        quiz_path = path.with_suffix(".quiz.json")
    if not quiz_path.is_file():
        problems.append(_problem(f"找不到题库：{quiz_path.name}", str(quiz_path)))
    else:
        problems.extend(validate_quiz_file(quiz_path, anchors or None))
    return problems


def validate_publication(base: Path, facts: CourseFacts, index: int, lesson: Path, quiz: Path) -> list[dict[str, str]]:
    """课程事实 + 已编译课时的统一发布门禁。"""
    problems = validate_curriculum(facts.curriculum())
    scope = facts.scope(index)
    problems.extend(validate_lesson(lesson, quiz, expected_facts={
        "title": scope["lesson"]["title"], "goal": scope["lesson"]["goal"],
    }))
    problems.extend(course_authenticity.audit_publication(base, facts, index, lesson, quiz))
    return problems[:40]
