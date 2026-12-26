"""Validate the compiler's projected curriculum against Lore's domain contracts."""
from __future__ import annotations

import hashlib
import random
import re
from datetime import date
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


def valid_exercise(item: Any) -> bool:
    if not isinstance(item, dict):
        return False
    question = item.get("prompt") or item.get("question") or item.get("q")
    if not isinstance(question, str) or not question.strip():
        return False
    if "opts" in item or "options" in item:
        options = item.get("opts", item.get("options"))
        answer = item.get("ans", item.get("correct", item.get("answer")))
        return (isinstance(options, list) and 2 <= len(options) <= 5
                and all(isinstance(v, str) and v.strip() for v in options)
                and len({" ".join(v.split()).casefold() for v in options}) == len(options)
                and type(answer) is int and 0 <= answer < len(options))
    answer = item.get("expected_output", item.get("answer"))
    return type(answer) in (int, float) or (isinstance(answer, str) and bool(answer.strip()))


def stage_breaks(nodes):
    previous = set()
    current = set()
    stage = None
    for node in nodes:
        key = node.get("milestone_id") or node.get("stage_index")
        if key != stage:
            previous, current = current, set()
            if stage is not None and not previous.intersection(node.get("requires") or []):
                yield f"{node.get('id')} 未承接上一阶段教授的能力"
            stage = key
        current.update(node.get("teaches") or [])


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
        return {"version": "course-quality.3", "checks": checks,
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
            valid = isinstance(exercises, list) and bool(exercises) and all(map(valid_exercise, exercises))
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
    coherence_problems.extend(problem(message) for message in stage_breaks(
        node for node in nodes if isinstance(node, dict)))

    stage_break_problems = list(stage_breaks(
        node for node in nodes if isinstance(node, dict)))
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
               skipped=not any(
                   isinstance(n, dict) and n.get("requires") for n in nodes
               ) and not stage_break_problems),
    ]
    all_problems = [item for check in checks for item in check["problems"]]
    summary = {
        "passed": sum(check["status"] == "passed" for check in checks),
        "failed": sum(check["status"] == "failed" for check in checks),
        "skipped": sum(check["status"] == "skipped" for check in checks),
    }
    return {"version": "course-quality.3", "checks": checks,
            "problems": all_problems, "summary": summary}


def quality_problems(data: dict[str, Any]) -> list[dict[str, str]]:
    return quality_report(data)["problems"]


def evaluate_course_quality(
    data: dict[str, Any],
    *,
    sample_size: int = 5,
    seed: str | None = None,
) -> dict[str, Any]:
    """Score a projected course with a reproducible teaching-quality rubric.

    Structural validation remains a hard gate. This evaluator adds a transparent
    quality signal for long-course review and samples lesson content without
    pretending that a generated course passed merely because its JSON is valid.
    """
    nodes = [node for node in (data.get("nodes") or []) if isinstance(node, dict)]
    if seed is None:
        seed = hashlib.sha256(repr(
            [(node.get("id"), node.get("title")) for node in nodes]
        ).encode("utf-8")).hexdigest()[:16]
    rng = random.Random(seed)
    if not 1 <= sample_size <= 20:
        raise ValueError("抽样数量必须在 1 到 20 之间")
    # Sample without replacement across the entire timeline, including late
    # stages. With five equally sized stages, each contributes one lesson.
    count = min(sample_size, len(nodes))
    sample = [rng.choice(nodes[i*len(nodes)//count:(i+1)*len(nodes)//count]) for i in range(count)]
    structural = quality_report(data)
    dimensions: list[dict[str, Any]] = []

    def add(dimension_id: str, title: str, score: float | None, evidence: list[str],
            problems: list[str] | None = None) -> None:
        score = round(max(0.0, min(100.0, score)), 1) if score is not None else None
        dimensions.append({
            "id": dimension_id,
            "title": title,
            "score": score,
            "status": "unassessed" if score is None else "passed" if score >= 75 else "review",
            "evidence": evidence[:6],
            "problems": (problems or [])[:6],
        })

    hard_problems = [item["message"] for item in structural["problems"]]
    add(
        "structure", "结构与硬门禁",
        100 if not hard_problems else max(0, 100 - 20 * len(hard_problems)),
        [f'{item["title"]}: {item["status"]}' for item in structural["checks"]],
        hard_problems,
    )

    goals = (data.get("contract", {}).get("must_have") or []) if isinstance(data.get("contract"), dict) else []
    covered = {
        item for node in nodes for item in (node.get("covers") or [])
        if isinstance(item, int)
    }
    goal_score = None if not goals else round(100 * len(covered & set(range(1, len(goals) + 1))) / len(goals), 1)
    if not goals:
        hard_problems.append("缺少可核验的学习目标")
    add("goal_coverage", "学习目标覆盖", goal_score,
        [f"覆盖需求 {sorted(covered)}", f"目标数 {len(goals)}"],
        [] if goal_score == 100 else ["存在未覆盖的学习目标"])

    levels = [node.get("difficulty") for node in nodes
              if isinstance(node.get("difficulty"), (int, float))]
    regressions = sum(levels[i] < levels[i - 1] for i in range(1, len(levels)))
    linked = sum(bool(node.get("requires")) for node in nodes[1:])
    jumps = [node["id"] for node in nodes if not node.get("checkpoint") and len(node.get("requires") or []) > 5]
    progression = None
    if len(levels) >= 2:
        progression = 100 - 25 * regressions
    elif len(nodes) > 1 and any(node.get("teaches") for node in nodes):
        progression = 100 * linked / (len(nodes)-1) - 10 * len(jumps)
    add("progression", "难度递进代理指标（先修与跨度）", progression,
        [f"显式难度点 {len(levels)}", f"有前置能力的后续课 {linked}/{max(0, len(nodes)-1)}"],
        ([f"发现 {regressions} 处难度回落"] if regressions else []) +
        [f"{key} 一次要求超过五项前置能力，请检查教学跨度" for key in jumps])

    practical = sum(str(node.get("kind") or "") in {"实操", "实验", "construction", "procedure"}
                    or bool(set(node.get("capability_kinds", [])) - {"concept"})
                    or bool(node.get("checkpoint")) for node in nodes)
    practical_score = round(100 * practical / len(nodes), 1) if nodes else 0
    add("engineering", "应用与实践比例", practical_score,
        [f"实操或验收课时 {practical}/{len(nodes)}"],
        ["课程偏重概念，缺少可交付实践"] if practical_score < 40 else [])

    lesson_map = data.get("lessons") if isinstance(data.get("lessons"), dict) else {}
    inspected = [str(node.get("id") or "") for node in sample]
    missing_text, invalid_tasks, repeated = [], [], []
    bodies, terms = set(), set()
    for node in nodes:
        lesson = lesson_map.get(node.get("id"), {}) if isinstance(lesson_map, dict) else {}
        lesson = lesson if isinstance(lesson, dict) else {}
        key = str(node.get("id") or "")
        body = lesson.get("body")
        body = re.sub(r"\s+", "", body) if isinstance(body, str) else ""
        if len(body) < 80:
            missing_text.append(f"{key} {lesson.get('issue') or '缺少有效课件正文'}")
        elif body in bodies:
            repeated.append(key)
        bodies.add(body)
        for term in lesson.get("terms") or []:
            if isinstance(term, dict) and term.get("term") and term.get("short_definition") and term["term"] in body:
                terms.add(term["term"])
        exercises = lesson.get("exercises", node.get("exercises"))
        expected_exercises = 4 if node.get("checkpoint") else 3
        if not (isinstance(exercises, list) and len(exercises) == expected_exercises
                and all(map(valid_exercise, exercises))
                and sum("opts" in q or "options" in q for q in exercises) == 2):
            invalid_tasks.append(key)
    text_problems = missing_text + [f"{key} 与前课正文完全重复" for key in repeated]
    task_problems = [
        f"{key} {lesson_map[key]['quiz_issue']}" if lesson_map.get(key, {}).get("quiz_issue") else
        f"{key} 缺少完整的两道单选、一道实操题"
        f"{'和一道独立验收题' if next((n.get('checkpoint') for n in nodes if n.get('id') == key), None) else ''}"
        "或答案无效"
        for key in invalid_tasks
    ]
    hard_problems.extend(text_problems + task_problems)
    add("content", "课件正文完整性", 100 * (len(nodes)-len(text_problems)) / max(1,len(nodes)),
        [f"全量检查 {len(nodes)} 课，分层抽样 {count} 课供复核", f"正文命中已释义术语 {len(terms)} 个"], text_problems)
    add("exercises", "练习与答案完整性", 100 * (len(nodes)-len(invalid_tasks)) / max(1,len(nodes)),
        [f"练习结构完整 {len(nodes)-len(invalid_tasks)}/{len(nodes)}"], task_problems)

    stage_ids = [node.get("stage_index") for node in nodes if node.get("stage_index") is not None]
    transitions = sum(stage_ids[i] != stage_ids[i - 1] for i in range(1, len(stage_ids)))
    breaks = list(stage_breaks(nodes))
    transition_score = 100 * (1 - len(breaks)/transitions) if transitions else None
    add("transitions", "阶段衔接", transition_score,
        [f"阶段切换 {transitions} 次"],
        breaks)
    evidence = data.get("research_evidence") or []
    recent = 0
    for item in evidence:
        try:
            age = (date.today() - date.fromisoformat(item["fetched_on"])).days
        except (ValueError, KeyError, TypeError):
            continue
        if 0 <= age <= 90 and item.get("content_hash") and item.get("source_type") in {"official", "educational"}:
            recent += 1
    add("freshness", "资料时效证据", 100 * recent / len(evidence) if evidence else None,
        [f"90 天内采集的可信正文 {recent}/{len(evidence)}", "采集日期不能证明每项技术结论均适用"],
        [] if recent else ["没有近期正文依据，版本及兼容性待核实"])

    weights = {
        "structure": 0.25, "goal_coverage": 0.2, "progression": 0.15,
        "engineering": 0.15, "content": 0.1, "exercises": 0.1, "transitions": 0.05,
    }
    scored = [(item["score"], weights[item["id"]]) for item in dimensions
              if item["score"] is not None and item["id"] in weights]
    total = round(sum(score * weight for score, weight in scored) / sum(weight for _, weight in scored), 1)
    return {
        "version": "course-quality.3",
        "seed": seed,
        "sampled_nodes": inspected,
        "sample_size": len(sample),
        "checked_lessons": len(nodes),
        "term_count": len(terms),
        "dimensions": dimensions,
        "score": total,
        "status": "passed" if total >= 75 and not hard_problems else "review",
        "hard_problems": hard_problems[:20],
    }


def quality_projection(facts: CourseFacts) -> dict[str, Any]:
    """Evaluate the actual typed facts without creating a second course model."""
    data = facts.curriculum(enriched=True)
    cards = {card.id: card for card in facts.plan.capabilities}
    planned = {row["id"]: row for row in facts.outlines()}
    for node in data["nodes"]:
        node["covers"] = sorted({i for key in node["teaches"] for i in cards[key].covers})
        node["capability_kinds"] = sorted({cards[key].kind for key in node["teaches"]})
    data["contract"] = facts.contract.model_dump()
    data["facts"] = {"nodes": {
        key: {"title": row["title"], "objective": row["goal"]} for key, row in planned.items()
    }}
    return data


def plan_quality(facts: CourseFacts) -> dict[str, Any]:
    report = quality_report(quality_projection(facts))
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
