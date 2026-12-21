"""Isolated adapter for the standalone Lore Curriculum Engine.

The desktop generator can use this module in shadow mode while the legacy
course compiler remains the default. Importing the adapter has no model or
filesystem side effects. The engine is loaded from the repository's
``curriculum-engine`` package and is therefore independently testable.
"""
from __future__ import annotations

import sys
from pathlib import Path
from typing import Any


def _engine_root() -> Path:
    # ``app`` lives at Lore-app/lore-desktop/backend/app while the standalone
    # engine is a sibling of ``lore-desktop`` under Lore-app.
    return Path(__file__).resolve().parents[3] / "curriculum-engine"


def _load_engine():
    root = _engine_root()
    source = root / "src"
    if str(source) not in sys.path:
        sys.path.insert(0, str(source))
    from lore_curriculum import design, evaluate, explain, repair, simulate, validate
    from lore_curriculum.schemas import Request
    return Request, design, evaluate, explain, repair, simulate, validate


def design_curriculum(payload: dict[str, Any]) -> dict[str, Any]:
    Request, design, *_ = _load_engine()
    return design(Request.model_validate(payload)).model_dump(mode="json")


def validate_curriculum(payload: dict[str, Any]) -> dict[str, Any]:
    Request, _, _, _, _, _, validate = _load_engine()
    from lore_curriculum.schemas import CurriculumPlan
    report = validate(CurriculumPlan.model_validate(payload))
    return report.model_dump(mode="json")


def simulate_curriculum(payload: dict[str, Any], learner: dict[str, Any] | None = None) -> dict[str, Any]:
    Request, _, _, _, _, simulate, _ = _load_engine()
    from lore_curriculum.schemas import CurriculumPlan
    report = simulate(CurriculumPlan.model_validate(payload), learner)
    return report.model_dump(mode="json")


def explain_node(payload: dict[str, Any], node_id: str) -> dict[str, Any]:
    Request, _, _, explain, _, _, _ = _load_engine()
    from lore_curriculum.schemas import CurriculumPlan
    return explain(CurriculumPlan.model_validate(payload), node_id)


def repair_curriculum(payload: dict[str, Any], findings: list[dict[str, Any]]) -> dict[str, Any]:
    Request, _, _, _, repair, _, _ = _load_engine()
    from lore_curriculum.schemas import CurriculumPlan, Finding
    plan = CurriculumPlan.model_validate(payload)
    return repair(plan, [Finding.model_validate(item) for item in findings]).model_dump(mode="json")


def request_from_course_facts(facts: Any) -> dict[str, Any]:
    """Translate approved Lore course facts into an isolated LCE request."""
    _load_engine()
    from lore_curriculum.schemas import (
        AssessmentSpec, Capability, EnvironmentRequirement, LearnerProfile,
        Request, Term,
    )
    contract = facts.contract
    project = facts.plan.project
    capabilities = []
    terms = []
    for item in facts.plan.capabilities:
        term_id = f"term.{item.id}"
        capabilities.append(Capability(
            id=item.id,
            title=item.name,
            requires=list(item.requires),
            terminology=[term_id],
            creates=[],
            demo=f"示范：{item.name}",
            practice=f"练习：{item.name}",
            evidence=item.evidence,
            recover=f"检查前置能力并重新完成：{item.name}",
            why=f"它直接支持课程交付：{contract.deliverable}",
            minutes=contract.minutes_per_lesson,
        ))
        terms.append(Term(
            id=term_id,
            title=item.name,
            requires=list(item.requires),
            at=item.id,
            meaning=f"本课程中的能力「{item.name}」",
            purpose=item.evidence,
            example=item.transfer,
            misconception="把听过名称误认为能够独立完成。",
        ))
    environment_at: dict[str, str] = {}
    for stage in facts.plan.milestones:
        for lesson in stage.lessons:
            for environment_id in lesson.environments:
                environment_at.setdefault(environment_id, lesson.teaches[0])

    environments = [
        EnvironmentRequirement(
            id=item.id, at=environment_at.get(
                item.id,
                facts.plan.milestones[0].lessons[0].teaches[0]
                if facts.plan.milestones and facts.plan.milestones[0].lessons
                else "start",
            ),
            purpose=item.purpose, owner="Lore",
            directory=item.entry_path or "课程工作区",
            setup="按课程环境说明创建或打开",
            run="按当前课时步骤运行",
            verify="观察课时要求的结果",
            cleanup="结束后停止课程环境",
            recover="重新创建课程环境并核对工作目录",
            status="unverified",
        )
        for item in project.environments
    ]
    request = Request(
        goal=contract.deliverable,
        learner=LearnerProfile(
            background="；".join(contract.known),
            skills={item.id: "unknown" for item in facts.plan.capabilities},
        ),
        lessons=contract.lessons,
        session_minutes=contract.minutes_per_lesson,
        assessment=AssessmentSpec(
            task=contract.deliverable,
            evidence="；".join(contract.acceptance),
            failure="无法独立完成交付或无法提供可观察证据",
            targets=[
                item.id for item in facts.plan.capabilities
                if set(item.covers) & set(facts.plan.final_checks)
            ] or [item.id for item in facts.plan.capabilities],
        ),
        capabilities=capabilities,
        terms=terms,
        environments=environments,
    )
    return request.model_dump(mode="json")


def shadow_design_for_facts(facts: Any) -> dict[str, Any]:
    """Run LCE beside the legacy compiler without changing its output."""
    request_payload = request_from_course_facts(facts)
    plan = design_curriculum(request_payload)
    return plan | {
        "shadow_source": "course-compiler.4",
        "validation": validate_curriculum(plan),
    }

