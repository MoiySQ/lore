from __future__ import annotations

from copy import deepcopy
from graphlib import CycleError

from .graph import Conflict, closure, reduce_edges, schedule
from .schemas import (
    Artifact, Capability, CurriculumPlan, Finding, LessonPlan, Request, TeachingState, ValidationReport,
)


def _request(value) -> Request:
    return value if isinstance(value, Request) else Request.model_validate(value)


def _finding(code, detail, node=""):
    return Finding(code=code, detail=detail, node=node)


def _terms(request, lesson_ids):
    by_id = {term.id: term for term in request.terms}
    out = []
    for key in lesson_ids:
        node = next(c for c in request.capabilities if c.id == key)
        for term_id in node.terminology:
            if term_id not in by_id:
                out.append(_finding("term", f"首次使用术语 {term_id} 前没有解释", key))
            elif not by_id[term_id].meaning.strip() or not by_id[term_id].purpose.strip():
                out.append(_finding("term", f"术语 {term_id} 缺少面向初学者的解释或用途", key))
    return out


def _artifact_sources(plan: CurriculumPlan, before: int) -> set[str]:
    sources: set[str] = set()
    for lesson in plan.lessons[:before]:
        for capability in plan.request.capabilities:
            if capability.id in lesson.teaches:
                sources.update(capability.creates)
    return sources


def _rebuild_states(plan: CurriculumPlan) -> None:
    explained = set(plan.learner.mastered())
    artifacts: set[str] = set()
    states: list[TeachingState] = []
    for lesson in plan.lessons:
        node = next(c for c in plan.request.capabilities if c.id == lesson.id)
        produced = [Artifact(id=item, source=node.id) for item in node.creates]
        artifacts.update(item.id for item in produced)
        states.append(TeachingState(
            lesson=lesson.id,
            explained=[lesson.id],
            assisted=[lesson.id],
            independent=sorted(explained | {lesson.id}),
            terms=list(node.terminology),
            artifacts=produced,
            environments=[node.environment] if node.environment else [],
        ))
        explained.add(node.id)
    plan.states = states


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
    for target in request.assessment.targets:
        graph.setdefault(target, [])
    try:
        lesson_ids, critical = schedule(graph, nodes)
    except (CycleError, KeyError):
        lesson_ids, critical = list(graph), []
        issues.append(_finding("cycle", "能力依赖图无法拓扑排序"))
    lesson_ids = [key for key in lesson_ids if key not in request.learner.mastered()]
    lessons = []
    states = []
    explained = set(request.learner.mastered())
    artifacts = set()
    blocked = set()
    for key in lesson_ids:
        node = nodes[key]
        node_blocked = bool(set(graph[key]) & blocked)
        missing = [p for p in graph[key] if p not in explained]
        unavailable = set(request.learner.unavailable)
        missing_resources = sorted(set(node.needs) & unavailable)
        if missing_resources:
            issues.append(_finding(
                "resource",
                f"课程 {key} 需要不可用资源：{', '.join(missing_resources)}",
                key,
            ))
            node_blocked = True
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
                node_blocked = True
        lesson = LessonPlan(id=key, teaches=[key], diagnostic=missing, review=list(explained & set(graph[key])),
                            checkpoint=node.evidence, minutes=node.minutes)
        if request.learner.skills.get(key, "unknown") in {"unknown", "reported"}:
            lesson.diagnostic.append(key)
        lessons.append(lesson)
        artifacts.update(node.creates)
        states.append(TeachingState(lesson=key, explained=[key], assisted=[key],
                                    independent=sorted(explained | {key}) if not node_blocked else [],
                                    terms=list(node.terminology),
                                    artifacts=[Artifact(id=a, source=key) for a in node.creates],
                                    environments=[node.environment] if node.environment else []))
        explained.add(key)
        if node_blocked:
            blocked.add(key)
    issues.extend(_terms(request, lesson_ids))
    minimum = len(lessons)
    feasible = not issues and (request.lessons is None or request.lessons >= minimum)
    if request.lessons is not None and request.lessons < minimum:
        issues.append(_finding("capacity", f"需要至少 {minimum} 课，当前限制为 {request.lessons} 课"))
        feasible = False
    if request.minutes is not None and sum(lesson.minutes for lesson in lessons) > request.minutes:
        issues.append(_finding("capacity", f"至少需要 {sum(lesson.minutes for lesson in lessons)} 分钟，当前限制为 {request.minutes} 分钟"))
        feasible = False
    plan = CurriculumPlan(request=request, learner=request.learner, lessons=lessons, dependencies=dependencies,
                          graph=reduce_edges(graph), relations=[], critical_path=critical,
                          minimum_lessons=minimum, issues=issues, states=states, feasible=feasible)
    return plan


def validate(plan) -> ValidationReport:
    plan = plan if isinstance(plan, CurriculumPlan) else CurriculumPlan.model_validate(plan)
    findings = list(plan.issues)
    if not plan.lessons and plan.request.assessment.targets:
        findings.append(_finding("goal", "验收目标没有对应课程"))
    taught = {key for lesson in plan.lessons for key in lesson.teaches}
    targets = set(plan.request.assessment.targets)
    if not targets.issubset(taught | plan.learner.mastered()):
        findings.append(_finding("goal", f"验收目标未覆盖 {sorted(targets - taught)}"))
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
        if i and lesson.checkpoint == plan.lessons[i - 1].checkpoint:
            findings.append(_finding("duplicate", f"{lesson.id} 与上一课没有可观察的新增成果", lesson.id))
    seen_terms = set()
    terms = {term.id: term for term in plan.request.terms}
    lesson_index = {lesson.id: index for index, lesson in enumerate(plan.lessons)}
    for lesson in plan.lessons:
        node = next(c for c in plan.request.capabilities if c.id == lesson.id)
        for term in node.terminology:
            if term in seen_terms:
                continue
            if term not in terms:
                findings.append(_finding("term", f"术语 {term} 未定义", lesson.id))
            else:
                definition = terms[term]
                declared_at = lesson_index.get(definition.at)
                current_at = lesson_index.get(lesson.id)
                if declared_at is None or current_at is None or declared_at > current_at:
                    findings.append(_finding(
                        "term",
                        f"术语 {term} 在首次使用后才安排解释",
                        lesson.id,
                    ))
                if not definition.meaning.strip() or not definition.purpose.strip():
                    findings.append(_finding(
                        "term",
                        f"术语 {term} 缺少面向初学者的解释或用途",
                        lesson.id,
                    ))
            seen_terms.add(term)
    coverage = len(targets & (taught | plan.learner.mastered())) / len(targets)
    hard = {"goal", "missing", "cycle", "prerequisite", "artifact", "environment", "term", "resource", "capacity"}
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
    environments = {environment.id: environment for environment in plan.request.environments}
    artifacts: set[str] = set()
    findings = []
    states = []
    for lesson in plan.lessons:
        if supplied_learner and lesson.diagnostic and not known.intersection(lesson.diagnostic) and any(
            levels.get(item, "unknown") in {"unknown", "reported"} for item in lesson.diagnostic
        ):
            findings.append(_finding("simulation_diagnostic", f"{lesson.id} 需要先完成基础诊断", lesson.id))
        for prereq in plan.graph.get(lesson.id, []):
            if prereq not in known:
                findings.append(_finding("simulation_prerequisite", f"开始 {lesson.id} 时还不会 {prereq}", lesson.id))
        node = next(c for c in plan.request.capabilities if c.id == lesson.id)
        unavailable = set(plan.learner.unavailable)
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
            if environment.at != lesson.id and all(item.lesson != environment.at for item in states):
                findings.append(_finding("simulation_environment", f"{lesson.id} 使用的环境 {node.environment} 尚未准备", lesson.id))
            if environment.status in {"failed"}:
                findings.append(_finding("simulation_environment", f"{lesson.id} 使用的环境 {node.environment} 当前不可用", lesson.id))
        missing_artifacts = set(node.uses) - artifacts
        if missing_artifacts:
            findings.append(_finding("simulation_artifact", f"{lesson.id} 缺少输入产物 {sorted(missing_artifacts)}", lesson.id))
        for term in node.terminology:
            if term not in terms:
                findings.append(_finding("simulation_term", f"{lesson.id} 首次使用未定义术语 {term}", lesson.id))
        produced = [Artifact(id=item, source=lesson.id) for item in node.creates]
        artifacts.update(item.id for item in produced)
        states.append(TeachingState(lesson=lesson.id, explained=[lesson.id], independent=[],
                                    artifacts=produced,
                                    terms=list(node.terminology),
                                    environments=[node.environment] if node.environment else []))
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
        nodes = {c.id: c for c in result.request.capabilities}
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
        result.lessons = [by_id[key] for key in ordered if key in by_id]
    _rebuild_states(result)
    result.issues = [f for f in result.issues if f.code not in {
        "prerequisite", "artifact", "simulation_prerequisite", "simulation_artifact",
    }]
    result.feasible = not result.issues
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
