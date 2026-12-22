"""Independent audits for the candidate graph produced by a planner/model.

The engine cannot infer missing domain knowledge from prose reliably. It can,
however, enforce the contract that makes reverse planning auditable: every
declared assessment requirement must be covered by a reachable capability and
every target must have a complete, teachable evidence chain.
"""
from __future__ import annotations

from .schemas import Finding, Request


def _reachable(target: str, graph: dict[str, list[str]]) -> set[str]:
    seen: set[str] = set()
    pending = [target]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        pending.extend(graph.get(current, []))
    return seen


def audit_candidate(request: Request, graph: dict[str, list[str]]) -> list[Finding]:
    findings: list[Finding] = []
    nodes = {item.id: item for item in request.capabilities}
    targets = set(request.assessment.targets)

    for target in sorted(targets - set(nodes)):
        findings.append(Finding(
            code="reverse_target",
            node=target,
            detail=f"验收目标 {target} 没有对应能力节点，无法从目标反推课程",
        ))

    reachable = set()
    for target in targets & set(nodes):
        reachable.update(_reachable(target, graph))

    # Requirements consume resources. Only available sources supply them.
    resources = set(request.learner.resources)
    for env in request.environments:
        if env.at in reachable and env.status != "failed":
            resources.update(env.resources)
    resources.difference_update(request.learner.unavailable)
    requirements = {item.id: item for item in request.assessment.requirements}
    if requirements:
        aliases = {
            alias: item.id
            for item in requirements.values()
            for alias in (item.id, item.action, item.evidence)
        }
        if request.assessment.steps:
            covered = {
                aliases.get(requirement, requirement)
                for step in request.assessment.steps
                if step.capability in reachable
                for requirement in step.covers
            }
        else:
            covered = {
                aliases.get(requirement, requirement)
                for node in request.capabilities
                if node.id in reachable
                for requirement in node.covers
            }
        for requirement in sorted(set(requirements) - covered):
            findings.append(Finding(
                code="reverse_coverage",
                node="",
                detail=f"验收要求 {requirement}（{requirements[requirement].action}）没有被任何目标闭包内的能力覆盖",
            ))
        for node in request.capabilities:
            unknown = {
                requirement for requirement in node.covers
                if aliases.get(requirement, requirement) not in requirements
            }
            if unknown:
                findings.append(Finding(
                    code="reverse_contract",
                    node=node.id,
                    detail=f"能力 {node.id} 声明了不存在的验收要求：{sorted(unknown)}",
                ))
        for requirement in requirements.values():
            if not requirement.action.strip() or not requirement.evidence.strip():
                findings.append(Finding(
                    code="reverse_contract",
                    detail=f"验收要求 {requirement.id} 缺少可执行动作或可观察证据",
                ))
            missing = set(requirement.prerequisites) - set(nodes)
            if missing:
                findings.append(Finding(
                    code="reverse_contract",
                    detail=f"验收要求 {requirement.id} 引用了不存在的前置能力：{sorted(missing)}",
                ))
            if requirement.terms:
                terms = {term.id: term for term in request.terms}
                missing_terms = set(requirement.terms) - set(terms)
                if missing_terms:
                    findings.append(Finding(
                        code="reverse_term",
                        detail=f"验收要求 {requirement.id} 引用了未定义术语：{sorted(missing_terms)}",
                    ))
            if requirement.resources:
                missing_resources = set(requirement.resources) - resources
                if missing_resources:
                    findings.append(Finding(
                        code="reverse_resource",
                        detail=f"验收要求 {requirement.id} 缺少资源来源：{sorted(missing_resources)}",
                    ))

    # An optional ordered assessment trace makes the reverse plan independently
    # auditable. Older requests remain valid and use the requirement-level
    # contract above.
    if request.assessment.steps:
        terms = {term.id for term in request.terms}
        previous: set[str] = set()
        assessed = {step.capability for step in request.assessment.steps}
        mapped = any(node.covers for node in nodes.values())
        covered_by_steps: set[str] = set()
        for step in request.assessment.steps:
            if not step.action.strip() or not step.evidence.strip():
                findings.append(Finding(
                    code="reverse_step_contract",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 缺少可执行动作或可观察证据",
                ))
            if step.capability not in nodes:
                findings.append(Finding(
                    code="reverse_step_capability",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 引用了不存在的能力 {step.capability}",
                ))
            elif step.capability not in reachable:
                findings.append(Finding(
                    code="reverse_step_coverage",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 的能力 {step.capability} 不在最终目标闭包中",
                ))
            missing = set(step.prerequisites) - set(nodes)
            if missing:
                findings.append(Finding(
                    code="reverse_step_contract",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 引用了不存在的前置能力：{sorted(missing)}",
                ))
            if step.capability in nodes:
                graph_prerequisites = set(graph.get(step.capability, []))
                if requirements:
                    # The final task need not repeat every preparatory lesson.
                    # Skills assessed again must still appear in dependency order.
                    graph_prerequisites = (_reachable(step.capability, graph) - {step.capability}) & assessed
                    if mapped:
                        taught = {aliases.get(r, r) for r in nodes[step.capability].covers}
                        missing_coverage = set(step.covers) - taught
                        if missing_coverage:
                            findings.append(Finding(
                                code="reverse_step_coverage", node=step.id,
                                detail=f"{step.capability} 未教授验收步骤声明的要求 {sorted(missing_coverage)}",
                            ))
                if not graph_prerequisites.issubset(previous):
                    findings.append(Finding(
                        code="reverse_step_order",
                        node=step.id,
                        detail=f"验收步骤 {step.id} 在前置能力完成前使用 {step.capability}",
                    ))
            if not set(step.prerequisites).issubset(previous):
                findings.append(Finding(
                    code="reverse_step_order",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 声明的前置能力尚未在更早步骤完成",
                ))
            missing_terms = set(step.terms) - terms
            if missing_terms:
                findings.append(Finding(
                    code="reverse_step_term",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 引用了未定义术语：{sorted(missing_terms)}",
                ))
            missing_resources = set(step.resources) - resources
            if missing_resources:
                findings.append(Finding(
                    code="reverse_step_resource",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 缺少资源来源：{sorted(missing_resources)}",
                ))
            unknown_covers = set(step.covers) - set(requirements)
            if unknown_covers:
                findings.append(Finding(
                    code="reverse_step_contract",
                    node=step.id,
                    detail=f"验收步骤 {step.id} 覆盖了不存在的验收要求：{sorted(unknown_covers)}",
                ))
            covered_by_steps.update(step.covers)
            previous.add(step.capability)
        for requirement in sorted(set(requirements) - covered_by_steps):
            findings.append(Finding(
                code="reverse_step_coverage",
                node=requirement,
                detail=f"验收要求 {requirement} 没有对应的可执行验收步骤",
            ))

    for target in sorted(targets & set(nodes)):
        node = nodes[target]
        if not node.evidence.strip():
            findings.append(Finding(
                code="reverse_evidence",
                node=target,
                detail=f"最终能力 {target} 没有可观察的掌握证据",
            ))

    return findings
