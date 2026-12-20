"""Validate the compiler's projected curriculum against Lore's domain contracts."""
from __future__ import annotations

from typing import Any

from . import curriculum_store
from .course_facts import CourseFacts
from .course_validation import validate_curriculum


def problem(message: str, line: str = "") -> dict[str, str]:
    return {"path": "course-facts.json", "line": line,
            "message": message, "owner": "课程编译器"}


def _check(check_id: str, title: str, problems: list[dict[str, str]], *,
           skipped: bool = False) -> dict[str, Any]:
    return {
        "id": check_id,
        "title": title,
        "status": "skipped" if skipped else ("failed" if problems else "passed"),
        "problems": problems,
    }


def quality_report(data: dict[str, Any]) -> dict[str, Any]:
    """Run deterministic checks that must hold before publication validation.

    These checks intentionally inspect only the projected curriculum. They catch
    graph corruption and missing final assessment even when the optional engine
    dependency is unavailable or returns a generic error.
    """
    nodes = data.get("nodes") if isinstance(data, dict) else None
    if not isinstance(nodes, list) or not nodes:
        missing = [problem("课程必须至少包含一个课时")]
        checks = [_check("structure", "结构完整性", missing)]
        for check_id, title in (("goal_coverage", "目标覆盖"), ("difficulty", "难度递进"),
                                ("facts", "课程事实"), ("examples", "示例可执行性"),
                                ("exercises", "练习有效性"), ("coherence", "跨课时连贯性")):
            checks.append(_check(check_id, title, [], skipped=True))
        return {"version": "course-quality.1", "checks": checks,
                "problems": missing, "summary": {"passed": 0, "failed": 1, "skipped": 6}}

    structure: list[dict[str, str]] = []
    ids = [node.get("id") for node in nodes if isinstance(node, dict)]
    seen: set[str] = set()
    for node_id in ids:
        if not isinstance(node_id, str) or not node_id.strip():
            structure.append(problem("课时必须提供非空节点 ID"))
        elif node_id in seen:
            structure.append(problem(f"节点 ID 重复：{node_id}"))
        else:
            seen.add(node_id)
    for node in nodes:
        if not isinstance(node, dict):
            structure.append(problem("课时必须是对象"))
            continue
        node_id = str(node.get("id") or "")
        prerequisites = node.get("prerequisites") or []
        if not isinstance(prerequisites, list):
            structure.append(problem(f"{node_id} 的前置课时必须是数组"))
            continue
        for prerequisite in prerequisites:
            if prerequisite not in seen:
                structure.append(problem(f"{node_id} 前置课时不存在：{prerequisite}"))
        if not str(node.get("title") or "").strip() or not str(node.get("objective") or "").strip():
            structure.append(problem(f"{node_id} 必须提供标题和学习目标"))
    edges = data.get("edges") or []
    if not isinstance(edges, list):
        structure.append(problem("课程边必须是数组"))
    else:
        for edge in edges:
            if not isinstance(edge, dict):
                structure.append(problem("课程边必须是对象"))
                continue
            source, target = edge.get("from"), edge.get("to")
            if source not in seen or target not in seen:
                structure.append(problem(f"课程边引用不存在的节点：{source} → {target}"))
    final = nodes[-1] if isinstance(nodes[-1], dict) else {}
    practice = str(final.get("practice") or "")
    # Planning projections carry the milestone deliverable in `practice`, while
    # enriched projections carry an explicit `checkpoint` object. A final
    # self-test is still insufficient, but a non-empty deliverable is a valid
    # planning-time checkpoint.
    if not final.get("checkpoint") and (
        not practice.strip() or practice.lstrip().startswith(("随堂自测", "练习"))
    ):
        structure.append(problem("最后一课必须包含结课验收"))

    goal_problems: list[dict[str, str]] = []
    contract = data.get("contract") if isinstance(data.get("contract"), dict) else {}
    goals = contract.get("must_have") or data.get("must_have") or []
    covered = set()
    for node in nodes:
        if isinstance(node, dict):
            covered.update(item for item in (node.get("covers") or []) if isinstance(item, int))
    if goals and set(range(1, len(goals) + 1)) - covered:
        missing = sorted(set(range(1, len(goals) + 1)) - covered)
        goal_problems.append(problem(f"学习目标未被课程覆盖：{missing}"))

    difficulty_problems: list[dict[str, str]] = []
    levels = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        value = node.get("difficulty")
        if isinstance(value, (int, float)):
            levels.append(value)
    for index in range(1, len(levels)):
        if levels[index] < levels[index - 1]:
            difficulty_problems.append(problem(
                f"难度递进不合法：第 {index} 课 {levels[index - 1]} → 第 {index + 1} 课 {levels[index]}"))
            break

    fact_problems: list[dict[str, str]] = []
    facts = data.get("facts") if isinstance(data.get("facts"), dict) else {}
    fact_nodes = facts.get("nodes") if isinstance(facts.get("nodes"), dict) else {}
    for node in nodes:
        if not isinstance(node, dict) or node.get("id") not in fact_nodes:
            continue
        expected = fact_nodes[node["id"]]
        if isinstance(expected, dict) and any(
            key in expected and str(node.get(key) or "").strip() != str(expected[key] or "").strip()
            for key in ("title", "objective")
        ):
            fact_problems.append(problem(f"课时事实不一致：{node['id']}"))

    example_problems: list[dict[str, str]] = []
    exercise_problems: list[dict[str, str]] = []
    for node in nodes:
        if not isinstance(node, dict):
            continue
        example = node.get("example")
        if example is not None:
            valid = isinstance(example, dict) and bool(str(example.get("body") or example.get("code") or "").strip())
            if not valid:
                example_problems.append(problem(f"示例不可执行：{node.get('id', '')}"))
        exercises = node.get("exercises")
        if exercises is not None:
            valid = isinstance(exercises, list) and bool(exercises) and all(
                isinstance(item, dict) and str(item.get("prompt") or item.get("question") or "").strip()
                and ("answer" in item or "expected_output" in item or "options" in item)
                for item in exercises
            )
            if not valid:
                exercise_problems.append(problem(f"练习无效：{node.get('id', '')}"))

    coherence_problems: list[dict[str, str]] = []
    taught: set[str] = set()
    for node in nodes:
        if not isinstance(node, dict):
            continue
        requires = set(node.get("requires") or [])
        if missing := requires - taught:
            coherence_problems.append(problem(
                f"跨课时能力依赖未满足：{node.get('id', '')} 缺少 {sorted(missing)}"))
        taught.update(item for item in (node.get("teaches") or []) if isinstance(item, str))

    checks = [
        _check("structure", "结构完整性", structure),
        _check("goal_coverage", "目标覆盖", goal_problems, skipped=not bool(goals)),
        _check("difficulty", "难度递进", difficulty_problems, skipped=len(levels) < 2),
        _check("facts", "课程事实", fact_problems, skipped=not bool(fact_nodes)),
        _check("examples", "示例可执行性", example_problems,
               skipped=not any(isinstance(n, dict) and "example" in n for n in nodes)),
        _check("exercises", "练习有效性", exercise_problems,
               skipped=not any(isinstance(n, dict) and "exercises" in n for n in nodes)),
        _check("coherence", "跨课时连贯性", coherence_problems,
               skipped=not any(isinstance(n, dict) and n.get("requires") for n in nodes)),
    ]
    all_problems = [item for check in checks for item in check["problems"]]
    summary = {
        "passed": sum(check["status"] == "passed" for check in checks),
        "failed": sum(check["status"] == "failed" for check in checks),
        "skipped": sum(check["status"] == "skipped" for check in checks),
    }
    return {"version": "course-quality.1", "checks": checks,
            "problems": all_problems, "summary": summary}


def quality_problems(data: dict[str, Any]) -> list[dict[str, str]]:
    return quality_report(data)["problems"]


def plan_quality(facts: CourseFacts) -> dict[str, Any]:
    """Evaluate the actual typed facts without creating a second course model."""
    data = facts.curriculum(enriched=True)
    cards = {card.id: card for card in facts.plan.capabilities}
    planned = {row["id"]: row for row in facts.outlines()}
    for node in data["nodes"]:
        node["covers"] = sorted({i for key in node["teaches"] for i in cards[key].covers})
    data["contract"] = facts.contract.model_dump()
    data["facts"] = {"nodes": {
        key: {"title": row["title"], "objective": row["goal"]} for key, row in planned.items()
    }}
    report = quality_report(data)
    # This is a check of prerequisite progression, not a subjective difficulty score.
    progression = next(item for item in report["checks"] if item["id"] == "difficulty")
    coherence = next(item for item in report["checks"] if item["id"] == "coherence")
    progression.update(title="难度递进（先修能力顺序）", status="failed" if coherence["problems"] else "passed",
                       problems=coherence["problems"])
    coherence["status"] = "failed" if coherence["problems"] else "passed"
    report["summary"] = {status: sum(item["status"] == status for item in report["checks"])
                         for status in ("passed", "failed", "skipped")}
    return report


async def validate_engine_curriculum(data: dict[str, Any]) -> list[dict[str, str]]:
    """Lore 原生课程图校验。保留 async 形状以便调用方无需改变编排。"""
    errors = [problem(item["message"], item.get("line", "")) for item in validate_curriculum(data)]
    errors.extend(problem(message) for message in curriculum_store.validate_curriculum(data))
    return list({item["message"]: item for item in errors}.values())[:20]


async def run_curriculum_gate(data: dict[str, Any]) -> list[dict[str, str]]:
    errors = quality_problems(data) + await validate_engine_curriculum(data)
    return list({item["message"]: item for item in errors}.values())[:20]
