from __future__ import annotations

from copy import deepcopy
from graphlib import CycleError

from .graph import Conflict, closure, reduce_edges, schedule
from .reverse import audit_candidate
from .schemas import (
    Artifact, CurriculumPlan, Dependency, Finding, LessonPlan, Request, TeachingState, ValidationReport,
)


def _request(value) -> Request:
    return value if isinstance(value, Request) else Request.model_validate(value)


def _finding(code, detail, node=""):
    return Finding(code=code, detail=detail, node=node)


def _terms(request, lesson_ids):
    by_id = {term.id: term for term in request.terms}
    positions = {key: i for i, key in enumerate(lesson_ids)}
    seen = set()
    out = []
    for key in lesson_ids:
        node = next(c for c in request.capabilities if c.id == key)
        for term_id in node.terminology:
            if term_id in seen:
                continue
            seen.add(term_id)
            if term_id not in by_id:
                out.append(_finding("term", f"首次使用术语 {term_id} 前没有解释", key))
            elif positions.get(by_id[term_id].at, len(lesson_ids)) > positions[key]:
                out.append(_finding("term", f"术语 {term_id} 在首次使用后才安排解释", key))
            elif not by_id[term_id].meaning.strip() or not by_id[term_id].purpose.strip():
                out.append(_finding("term", f"术语 {term_id} 缺少面向初学者的解释或用途", key))
    return out


def design(value) -> CurriculumPlan:
    request = _request(value)
    try:
        dependencies = closure(request)
    except Conflict as error:
        dependencies = {c.id: list(c.requires) for c in request.capabilities}
        issues = [error.issue]
    else:
        issues = []
    nodes = {c.id: c for c in request.capabilities}
    graph = {key: [p for p in reqs if p in dependencies] for key, reqs in dependencies.items()}
    issues.extend(audit_candidate(request, graph))
    for target in request.assessment.targets:
        if target in nodes:
            graph.setdefault(target, [])
    try:
        lesson_ids, critical = schedule(graph, nodes)
    except (CycleError, KeyError):
        lesson_ids, critical = list(graph), []
        issues.append(_finding("cycle", "能力依赖图无法拓扑排序"))
    lesson_ids = [key for key in lesson_ids if key not in request.learner.mastered()]
    if request.sequence:
        positions = {key: i for i, key in enumerate(request.sequence)}
        if (len(positions) != len(request.sequence) or set(positions) != set(lesson_ids) or
                any(positions[p] >= positions[k] for k in lesson_ids for p in graph[k] if p in positions)):
            issues.append(_finding("prerequisite", "指定教学顺序与必要前置或目标范围冲突"))
        else:
            lesson_ids = list(request.sequence)
    lessons = []
    explained = set(request.learner.mastered())
    artifacts = set()
    for key in lesson_ids:
        node = nodes[key]
        if node.minutes > request.session_minutes:
            issues.append(_finding("capacity", f"{key} 需要 {node.minutes} 分钟，单课限制为 {request.session_minutes} 分钟", key))
        missing = [p for p in graph[key] if p not in explained]
        unavailable = set(request.learner.unavailable)
        missing_resources = sorted(set(node.needs) & unavailable)
        if missing_resources:
            issues.append(_finding(
                "resource",
                f"课程 {key} 需要不可用资源：{', '.join(missing_resources)}",
                key,
            ))
        if node.environment and not any(e.id == node.environment for e in request.environments):
            issues.append(_finding("environment", f"课程使用未声明的环境 {node.environment}", key))
        elif node.environment:
            environment = next(e for e in request.environments if e.id == node.environment)
            position = {lesson.id: i for i, lesson in enumerate(lessons)}
            # ``key`` is the lesson currently being constructed, so it is not
            # present in ``position`` yet. Any environment declared for an
            # earlier capability is ready. A later or unknown ``at`` value is
            # a real ordering defect.
            if environment.at != key and environment.at not in position:
                issues.append(_finding("environment", f"环境 {node.environment} 在使用后才准备", key))
        for artifact in node.uses:
            if artifact not in artifacts:
                issues.append(_finding("artifact", f"使用尚未产生的学习产物 {artifact}", key))
        lesson = LessonPlan(
            id=key, teaches=[key], diagnostic=missing, review=sorted(explained & set(graph[key])),
            checkpoint=node.evidence, minutes=node.minutes, uses=list(node.uses),
            creates=list(node.creates), terms=list(node.terminology),
            environment=node.environment, expected=node.evidence, recovery=node.recover,
        )
        if request.learner.skills.get(key, "unknown") in {"unknown", "reported"}:
            lesson.diagnostic.append(key)
        lessons.append(lesson)
        artifacts.update(node.creates)
        explained.add(key)
    issues.extend(_terms(request, lesson_ids))
    minimum = len(lessons)
    feasible = not issues and (request.lessons is None or request.lessons >= minimum)
    if request.lessons is not None and request.lessons < minimum:
        issues.append(_finding("capacity", f"需要至少 {minimum} 课，当前限制为 {request.lessons} 课"))
        feasible = False
    if request.minutes is not None and sum(lesson.minutes for lesson in lessons) > request.minutes:
        issues.append(_finding("capacity", f"至少需要 {sum(lesson.minutes for lesson in lessons)} 分钟，当前限制为 {request.minutes} 分钟"))
        feasible = False
    relations = [Dependency(source=p, target=k, kind="required") for k, ps in graph.items() for p in ps]
    relations.extend(Dependency(source=k, target=nodes[k].milestone, kind="coverage")
                     for k in lesson_ids if nodes[k].milestone.strip())
    plan = CurriculumPlan(request=request, learner=request.learner, lessons=lessons, dependencies=dependencies,
                          graph=reduce_edges(graph), relations=relations, critical_path=critical,
                          minimum_lessons=minimum, issues=issues, feasible=feasible)
    plan.states = simulate(plan).states
    return plan


def validate(plan) -> ValidationReport:
    plan = plan if isinstance(plan, CurriculumPlan) else CurriculumPlan.model_validate(plan)
    findings = list(plan.issues)
    try:
        expected = closure(plan.request)
    except Conflict as error:
        expected = plan.dependencies
        if error.issue not in findings:
            findings.append(error.issue)
    else:
        if expected != plan.dependencies or reduce_edges(expected) != plan.graph:
            findings.append(_finding("prerequisite", "保存的依赖图与原始目标反推结果不一致"))
    for finding in audit_candidate(plan.request, expected):
        if finding not in findings:
            findings.append(finding)
    if not plan.lessons and set(plan.request.assessment.targets) - plan.learner.mastered():
        findings.append(_finding("goal", "验收目标没有对应课程"))
    taught = {key for lesson in plan.lessons for key in lesson.teaches}
    targets = set(plan.request.assessment.targets)
    if not targets.issubset(taught | plan.learner.mastered()):
        findings.append(_finding("goal", f"验收目标未覆盖 {sorted(targets - taught)}"))
    seen_activities = set()
    for i, lesson in enumerate(plan.lessons):
        for prereq in plan.graph.get(lesson.id, []):
            if prereq not in {k for prior in plan.lessons[:i] for k in prior.teaches} | plan.learner.mastered():
                findings.append(_finding("prerequisite", f"{lesson.id} 在 {prereq} 之前使用", lesson.id))
        node = next(c for c in plan.request.capabilities if c.id == lesson.id)
        produced = {artifact for prior in plan.lessons[:i]
                    for prior_node in plan.request.capabilities if prior_node.id in prior.teaches
                    for artifact in prior_node.creates}
        for artifact in node.uses:
            if artifact not in produced:
                findings.append(_finding("artifact", f"{lesson.id} 使用尚未产生的学习产物 {artifact}", lesson.id))
        activity = tuple("".join(t.split()).casefold() for t in (lesson.checkpoint, node.demo, node.practice))
        if activity in seen_activities:
            findings.append(_finding("duplicate", f"{lesson.id} 与此前课程没有可观察的新增成果", lesson.id))
        seen_activities.add(activity)
    for issue in _terms(plan.request, [lesson.id for lesson in plan.lessons]):
        if issue not in findings:
            findings.append(issue)
    coverage = len(targets & (taught | plan.learner.mastered())) / len(targets)
    hard = {
        "goal", "missing", "cycle", "prerequisite", "artifact", "environment",
        "term", "resource", "capacity", "duplicate_id", "reverse_target",
        "reverse_coverage", "reverse_contract", "reverse_evidence",
        "reverse_term", "reverse_resource",
        "reverse_step_contract", "reverse_step_capability", "reverse_step_coverage",
        "reverse_step_order", "reverse_step_term", "reverse_step_resource",
    }
    scores = {
        "目标与验收": coverage * 20,
        "前置完整": 20 if not any(f.code in {"missing", "prerequisite", "cycle"} for f in findings) else 0,
        "跨度控制": 15 if not any(f.code == "capacity" for f in findings) else 0,
        "可理解性": 15 if not any(f.code == "term" for f in findings) else 0,
        "实践": 10 if all(l.checkpoint for l in plan.lessons) else 0,
        "连贯性": 10 if not any(f.code == "duplicate" for f in findings) else 0,
        "复习与迁移": 5 if all(l.review or i == 0 for i, l in enumerate(plan.lessons)) else 0,
        "环境": 5 if not any(f.code == "environment" for f in findings) else 0,
    }
    score = sum(scores.values()) / 100
    hard |= {"duplicate"}
    return ValidationReport(findings=findings, states=plan.states, scores=scores, score=score,
                            coverage=coverage, passed=not any(f.code in hard for f in findings)
                            and coverage == 1 and score >= 0.85)


def simulate(plan, learner=None) -> ValidationReport:
    plan = deepcopy(plan if isinstance(plan, CurriculumPlan) else CurriculumPlan.model_validate(plan))
    supplied_learner = learner is not None
    if learner is None:
        known = set(plan.learner.mastered())
        levels = dict(plan.learner.skills)
    elif isinstance(learner, dict):
        levels = dict(learner.get("skills", {}))
        known = {key for key, value in levels.items() if value in {"independent", "transfer"}}
    else:
        levels = dict(getattr(learner, "skills", {}))
        known = {key for key, value in levels.items() if value in {"independent", "transfer"}}
    terms = {term.id: term for term in plan.request.terms}
    explained_terms = set()
    environments = {environment.id: environment for environment in plan.request.environments}
    artifacts: set[str] = set()
    findings = []
    states = []
    initial = sorted(known)
    unavailable = set(plan.learner.unavailable)
    if supplied_learner:
        unavailable.update(learner.get("unavailable", []) if isinstance(learner, dict) else learner.unavailable)
    for lesson in plan.lessons:
        before = len(findings)
        if supplied_learner and lesson.diagnostic and not known.intersection(lesson.diagnostic) and any(
            levels.get(item, "unknown") in {"unknown", "reported"} for item in lesson.diagnostic
        ):
            findings.append(_finding("simulation_diagnostic", f"{lesson.id} 需要先完成基础诊断", lesson.id))
        for prereq in plan.graph.get(lesson.id, []):
            if prereq not in known:
                findings.append(_finding("simulation_prerequisite", f"开始 {lesson.id} 时还不会 {prereq}", lesson.id))
        node = next(c for c in plan.request.capabilities if c.id == lesson.id)
        missing_resources = sorted(set(node.needs) & unavailable)
        if missing_resources:
            findings.append(_finding(
                "simulation_resource",
                f"{lesson.id} 需要不可用资源：{', '.join(missing_resources)}",
                lesson.id,
            ))
        if node.environment and node.environment not in environments:
            findings.append(_finding("simulation_environment", f"{lesson.id} 找不到环境 {node.environment}", lesson.id))
        elif node.environment:
            environment = environments[node.environment]
            if environment.at != lesson.id and environment.at not in known:
                findings.append(_finding("simulation_environment", f"{lesson.id} 使用的环境 {node.environment} 尚未准备", lesson.id))
            if environment.status in {"failed"}:
                findings.append(_finding("simulation_environment", f"{lesson.id} 使用的环境 {node.environment} 当前不可用", lesson.id))
        missing_artifacts = set(node.uses) - artifacts
        if missing_artifacts:
            findings.append(_finding("simulation_artifact", f"{lesson.id} 缺少输入产物 {sorted(missing_artifacts)}", lesson.id))
        definitions = [term.id for term in terms.values() if term.at == lesson.id]
        for term in node.terminology:
            if term not in terms:
                findings.append(_finding("simulation_term", f"{lesson.id} 首次使用未定义术语 {term}", lesson.id))
            elif term not in definitions and term not in explained_terms:
                findings.append(_finding("simulation_term", f"{term} 尚未讲解", lesson.id))
        if len(findings) != before:
            states.append(TeachingState(lesson=lesson.id, independent=initial, known=sorted(known)))
            continue
        produced = [Artifact(id=item, source=lesson.id) for item in node.creates]
        artifacts.update(item.id for item in produced)
        states.append(TeachingState(lesson=lesson.id, explained=[lesson.id], independent=initial,
                                    assisted=[lesson.id], planned_practice=list(lesson.teaches),
                                    artifacts=produced,
                                    terms=list(node.terminology),
                                    environments=[node.environment] if node.environment else [],
                                    known=sorted(known | {lesson.id}),
                                    demonstrated=[lesson.id], guided=[lesson.id],
                                    independent_practice=list(lesson.teaches),
                                    term_defined=definitions))
        explained_terms.update(definitions)
        known.add(lesson.id)
    return ValidationReport(findings=findings, states=states, passed=not findings,
                            coverage=1 if not findings else 0,
                            score=1 if not findings else 0)


def repair(plan, findings) -> CurriculumPlan:
    result = deepcopy(plan)
    if result.rounds >= 2:
        return result
    result.rounds += 1
    if any(f.code in {"prerequisite", "artifact", "simulation_prerequisite", "simulation_artifact"} for f in findings):
        remaining = set(result.graph)
        ordered: list[str] = []
        while remaining:
            ready = [key for key in remaining if not (set(result.graph.get(key, [])) & remaining)]
            if not ready:
                break
            ready.sort(key=lambda key: (len(result.graph.get(key, [])), key))
            ordered.extend(ready)
            remaining.difference_update(ready)
        by_id = {lesson.id: lesson for lesson in result.lessons}
        if set(ordered) == set(by_id):
            result.lessons = [by_id[key] for key in ordered]
    result.states = simulate(result).states
    result.issues = [f for f in result.issues if f.code not in {
        "prerequisite", "artifact", "simulation_prerequisite", "simulation_artifact",
    }]
    result.feasible = evaluate(result).passed
    result.history.append(list(findings))
    return result


def explain(plan, node_id):
    plan = plan if isinstance(plan, CurriculumPlan) else CurriculumPlan.model_validate(plan)
    node = next(c for c in plan.request.capabilities if c.id == node_id)
    requires = set(plan.graph.get(node_id, []))
    frontier = list(requires)
    while frontier:
        parent = frontier.pop()
        for ancestor in plan.graph.get(parent, []):
            if ancestor not in requires:
                requires.add(ancestor)
                frontier.append(ancestor)
    return {"id": node.id, "title": node.title, "requires": list(requires),
            "why": node.why or plan.request.goal, "evidence": node.evidence,
            "lesson": next((i + 1 for i, l in enumerate(plan.lessons) if node_id in l.teaches), None)}


def evaluate(plan, rubric=None):
    report = validate(plan)
    simulation = simulate(plan)
    report.findings.extend(simulation.findings)
    report.states = simulation.states
    report.passed = report.passed and simulation.passed and not simulation.findings
    if simulation.findings:
        report.scores["实操模拟"] = 0
        report.score = sum(report.scores.values()) / 105
    return report
