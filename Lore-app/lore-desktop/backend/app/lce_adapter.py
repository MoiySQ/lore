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
        AssessmentRequirement, AssessmentSpec, Capability, EnvironmentRequirement, LearnerProfile,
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
    environment_for: dict[str, str] = {}
    for stage in facts.plan.milestones:
        for lesson in stage.lessons:
            for environment_id in lesson.environments:
                environment_at.setdefault(environment_id, lesson.teaches[0])
                for capability_id in lesson.teaches:
                    environment_for.setdefault(capability_id, environment_id)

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
    requirement_ids = {
        index: f"requirement.{index}"
        for index in range(1, len(contract.acceptance) + 1)
    }
    requirements = [
        AssessmentRequirement(
            id=requirement_ids[index],
            action=text,
            evidence=text,
        )
        for index, text in enumerate(contract.acceptance, 1)
    ]
    final_checks = set(facts.plan.final_checks)
    translated_capabilities = []
    for source, item in zip(facts.plan.capabilities, capabilities):
        covers = [
            requirement_ids[number]
            for number in source.covers
            if number in requirement_ids
        ]
        translated_capabilities.append(item.model_copy(update={
            "covers": covers, "environment": environment_for.get(item.id),
        }))
    target_ids = [
        item.id
        for source, item in zip(facts.plan.capabilities, translated_capabilities)
        if final_checks.intersection(source.covers)
    ]
    if not target_ids:
        raise ValueError("课程结课验收没有映射到任何能力节点")
    by_id = {item.id: item for item in translated_capabilities}
    reachable: set[str] = set()
    pending = list(target_ids)
    while pending:
        current = pending.pop()
        if current in reachable or current not in by_id:
            continue
        reachable.add(current)
        pending.extend(by_id[current].requires)
    ordered_ids = []
    for stage in facts.plan.milestones:
        for lesson in stage.lessons:
            for teaches in lesson.teaches:
                if teaches in reachable and teaches not in ordered_ids:
                    ordered_ids.append(teaches)
    steps = [
        {
            "id": f"step.{index}",
            "action": f"完成能力「{by_id[capability_id].title}」",
            "evidence": by_id[capability_id].evidence,
            "capability": capability_id,
            "prerequisites": [
                prerequisite for prerequisite in by_id[capability_id].requires
                if prerequisite in reachable
            ],
            "terms": list(by_id[capability_id].terminology),
            "covers": list(by_id[capability_id].covers),
        }
        for index, capability_id in enumerate(ordered_ids, 1)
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
            requirements=requirements,
            steps=steps,
            targets=target_ids,
        ),
        capabilities=translated_capabilities,
        terms=terms,
        environments=environments,
    )
    return request.model_dump(mode="json")


def capability_kind(practice: str, title: str, has_requirements: bool) -> str:
    # Reporting an observation or running a supplied example isn't authoring code.
    if any(word in practice for word in ("编写", "实现", "创建", "制作", "修改", "生成", "写一个", "写程序", "写代码", "写脚本")):
        return "construction"
    if any(word in title for word in ("核对", "检查", "验证", "验收", "排查")):
        return "verification"
    return "procedure" if has_requirements else "concept"


def facts_from_plan(
    payload: dict[str, Any],
    *,
    subject: str | None = None,
    level: str = "入门",
    route: str = "反推引擎",
    contract: Any = None,
    domain: Any = None,
    research_hash: str = "",
) -> Any:
    """Map a validated LCE reverse-designed plan into Lore ``CourseFacts``.

    The engine owns the roadmap: assessment requirements, capability cards,
    dependency order, milestones and the lesson sequence.  This bridge only
    projects that plan onto the desktop runtime's facts schema so existing
    progress tracking, lesson material generation and UI nodes can consume
    an engine-designed course without a second planner.
    """
    _, _, evaluate, _, _, _, validate = _load_engine()
    from lore_curriculum.schemas import CurriculumPlan

    plan = CurriculumPlan.model_validate(payload).model_dump(mode="json")
    report = evaluate(plan)
    if not report.passed:
        codes = "、".join(dict.fromkeys(item.code for item in report.findings))
        raise ValueError(f"反推引擎计划未通过校验：{codes}")
    request = plan["request"]
    assessment = request["assessment"]
    requirements = assessment.get("requirements") or []
    if not requirements or len(requirements) > 40:
        raise ValueError("反推引擎计划必须包含 1 至 40 条可验收需求")
    requirement_ids = [item["id"] for item in requirements]
    index_of = {key: number for number, key in enumerate(requirement_ids, 1)}

    def clip(value: Any, limit: int = 1200, fallback: str = "") -> str:
        text = str(value or "").strip() or fallback
        if len(text) > limit:
            text = text[: limit - 1].rstrip() + "…"
        return text

    must_have: list[str] = []
    for position, item in enumerate(requirements, 1):
        action = clip(item.get("action"), fallback=f"完成需求 {position}")
        if action in must_have:
            action = clip(f"{action}（{clip(item.get('evidence'), 80, item['id'])}）")
        if action in must_have:
            action = clip(f"{action}（{item['id']}）")
        must_have.append(action)

    covers_of: dict[str, list[int]] = {}
    for cap in request.get("capabilities", []):
        covers_of[cap["id"]] = [index_of[key] for key in cap.get("covers", []) if key in index_of]
    for step in assessment.get("steps", []):
        cap_id = step.get("capability")
        if not cap_id:
            continue
        bucket = covers_of.setdefault(cap_id, [])
        for key in step.get("covers", []):
            if key in index_of and index_of[key] not in bucket:
                bucket.append(index_of[key])

    capability_rows = []
    designs: dict[str, dict[str, str]] = {}
    for cap in request.get("capabilities", []):
        practice = str(cap.get("practice") or "")
        title = str(cap.get("title") or "")
        kind = capability_kind(practice, title, bool(cap.get("requires")))
        design = {
            "demo": str(cap.get("demo") or "").strip()[:1600],
            "practice": str(cap.get("practice") or "").strip()[:1600],
            "recover": str(cap.get("recover") or "").strip()[:1600],
            "why": str(cap.get("why") or "").strip()[:1600],
        }
        designs[cap["id"]] = {name: value for name, value in design.items() if value}
        capability_rows.append({
            "id": cap["id"],
            "name": clip(title, 300, cap["id"]),
            "requires": list(cap.get("requires", [])),
            "evidence": clip(cap.get("evidence"), fallback=f"能够独立完成「{cap['id']}」"),
            "transfer": clip(practice or cap.get("why") or cap.get("evidence"), fallback="迁移到新情境完成任务"),
            "covers": covers_of.get(cap["id"], []),
            "kind": kind,
            "verification": "hybrid",
        })
    if not capability_rows:
        raise ValueError("反推引擎计划没有能力卡")
    capability_by_id = {item["id"]: item for item in capability_rows}
    capability_by_id.update({cap["id"]: {"milestone": cap.get("milestone"), "title": cap.get("title")}
                             for cap in request.get("capabilities", [])})

    environment_specs: list[dict[str, Any]] = []
    environment_ids: set[str] = set()
    for item in request.get("environments") or []:
        env_id = str(item.get("id") or "").strip()
        if not env_id:
            continue
        purpose = clip(item.get("purpose"), 600, "用于完成本课程的实践任务")
        name = clip(item.get("name"), 80, "") or purpose[:60]
        kind = str(item.get("kind") or "generic").strip().lower()
        if kind not in {"web_lab", "python_runtime", "node_runtime", "data_workspace", "external", "generic"}:
            kind = "generic"

        def steps(key: str, limit: int = 12) -> list[str]:
            values = [clip(line, 400) for line in str(item.get(key) or "").splitlines() if clip(line, 400)]
            return values[:limit]

        setup = steps("setup") or ["按本课说明准备本地练习目录"]
        verify = steps("verify") or ["核对本课实操要求的输出"]
        cleanup = steps("cleanup")
        environment_specs.append({
            "id": env_id,
            "name": name,
            "kind": kind,
            "purpose": purpose,
            "setup": setup,
            "verify": verify,
            "cleanup": cleanup or ["结束后停止正在运行的进程并保留练习文件"],
            "network": "local",
        })
        environment_ids.add(env_id)

    used_titles: set[str] = set()
    milestone_order: list[str] = []
    grouped: dict[str, dict[str, Any]] = {}
    for lesson in plan.get("lessons", []):
        teaches = [key for key in lesson.get("teaches", []) if key in capability_by_id]
        if not teaches:
            raise ValueError(f"课时 {lesson.get('id')} 没有映射到任何能力")
        anchor = capability_by_id[teaches[0]]
        label = clip(anchor.get("milestone") or "", 80) or "阶段"
        if label not in grouped:
            milestone_order.append(label)
            grouped[label] = {"label": label, "capabilities": [], "lessons": []}
        titles = [clip(capability_by_id[key].get("title"), 120, key) for key in teaches]
        title = "与".join(dict.fromkeys(titles)) if len(titles) <= 2 else "、".join(titles[:3]) + "等"
        title = clip(title, 200, lesson.get("id", "课时"))
        if title in used_titles:
            title = clip(f"{title}（{lesson.get('id', len(used_titles) + 1)}）", 200)
        counter = 2
        base_title = title
        while title in used_titles:
            title = clip(f"{base_title}·{counter}", 200)
            counter += 1
        used_titles.add(title)
        evidence = "；".join(clip(capability_by_id[key].get("evidence"), 300) for key in teaches)
        milestone_caps = [capability_by_id.get(key) for key in teaches]
        goal = clip(evidence or title, 600, f"完成「{title}」")
        embedded_environments = []
        for environment_id in [lesson.get("environment"), *(lesson.get("environments") or [])]:
            if environment_id and environment_id in environment_ids and environment_id not in embedded_environments:
                embedded_environments.append(environment_id)
        grouped[label]["lessons"].append({
            "title": title, "teaches": teaches, "goal": goal,
            "environments": embedded_environments,
            "embedded_tools": [],
        })
        for key in teaches:
            if key not in grouped[label]["capabilities"]:
                grouped[label]["capabilities"].append(key)

    milestones = []
    for number, label in enumerate(milestone_order, 1):
        group = grouped[label]
        stage_evidence: list[str] = []
        for key in group["capabilities"]:
            item = clip(capability_by_id[key].get("evidence"), 400)
            if item and item not in stage_evidence:
                stage_evidence.append(item)
        for extra in (assessment.get("evidence"), assessment.get("task")):
            item = clip(extra, 400)
            if len(stage_evidence) >= 2:
                break
            if item and item not in stage_evidence:
                stage_evidence.append(item)
        if len(stage_evidence) < 2:
            stage_evidence.append(f"向同伴或评审展示「{label}」阶段成果并说明核对过程。")
        last_title = group["lessons"][-1]["title"]
        milestones.append({
            "id": f"stage-{number:02d}",
            "deliverable": clip(f"完成「{label}」阶段任务：{last_title}", 400),
            "evidence": stage_evidence,
            "variant": clip(f"换一份新输入，独立完成「{label}」阶段任务并提交可核对证据。", 400),
            "lessons": group["lessons"],
        })

    environment_text = "；".join(
        clip(item.get("purpose") or item.get("id"), 200) for item in (request.get("environments") or [])
    ) or "按课程说明准备本地学习环境与练习文件"
    deliverable = clip(assessment.get("task"), fallback=clip(request.get("goal"), 300, "完成课程项目"))
    acceptance = []
    for value in [assessment.get("evidence"), *(f"需求验收：{clip(item.get('evidence'), 300)}" for item in requirements[:3])]:
        item = clip(value, 400)
        if item and item not in acceptance:
            acceptance.append(item)
    if not acceptance:
        acceptance = ["能够独立完成交付物并展示可观察的验收证据"]
    known: list[str] = []
    background = clip((request.get("learner") or {}).get("background"), 300)
    if background:
        known.append(background)
    constraints = []
    failure = clip(assessment.get("failure"), 500)
    if failure:
        constraints.append(clip(f"未达到以下任一要求即视为未完成：{failure}", 1200))

    from .course_facts import CourseFacts, domain_profile

    assumptions: list[str] = []
    out_of_scope: list[str] = []
    if contract is not None:
        # The engine's assessment checks become the contract's must_have list
        # above.  Keep the learner's own contract facts around them so the
        # desktop UI, research evidence and lesson generator see one contract.
        known = [clip(item, 300) for item in (getattr(contract, "known", None) or known) if clip(item, 300)]
        environment_text = clip(getattr(contract, "environment", ""), 600) or environment_text
        deliverable = clip(getattr(contract, "deliverable", ""), 400) or deliverable
        merged: list[str] = []
        for item in [*(getattr(contract, "acceptance", None) or []), *acceptance]:
            text = clip(item, 400)
            if text and text not in merged:
                merged.append(text)
        acceptance = merged[:8] or acceptance
        merged_constraints: list[str] = []
        for item in [*(getattr(contract, "constraints", None) or []), *constraints]:
            text = clip(item, 1200)
            if text and text not in merged_constraints:
                merged_constraints.append(text)
        constraints = merged_constraints
        assumptions = [clip(item, 1200) for item in (getattr(contract, "assumptions", None) or []) if clip(item, 1200)]
        out_of_scope = [clip(item, 1200) for item in (getattr(contract, "out_of_scope", None) or []) if clip(item, 1200)]
        subject_text = clip(getattr(contract, "subject", ""), 120, "自定义课程") or clip(subject or request.get("goal"), 120, "自定义课程")
        level = clip(getattr(contract, "level", ""), 60, level) or level
        minutes_per_lesson = int(getattr(contract, "minutes_per_lesson", 0) or request.get("session_minutes") or 40)
        route = clip(getattr(contract, "route", ""), 60, route) or route
    else:
        subject_text = clip(subject or request.get("goal"), 120, "自定义课程")
        minutes_per_lesson = int(request.get("session_minutes") or 40)
    profile = domain if domain is not None else domain_profile(deliverable)
    profile_payload = profile.model_dump(mode="json") if hasattr(profile, "model_dump") else profile
    term_rows: list[dict[str, Any]] = []
    for term in request.get("terms") or []:
        term_id = str(term.get("id") or "").strip()
        key = term_id.split(".", 1)[-1] if term_id else ""
        lesson_id = str(term.get("at") or "").strip()
        if not key:
            continue
        if lesson_id not in capability_by_id:
            raise ValueError(f"术语 {term_id} 指向未教授的课时 {lesson_id}")
        meaning = clip(term.get("meaning"), 600, "本课程需要理解的核心术语")
        term_rows.append({
            "key": key,
            "term": clip(term.get("title"), 80, key),
            "aliases": [clip(alias, 80) for alias in (term.get("aliases") or []) if clip(alias, 80)][:8],
            "meaning": meaning,
            "purpose": clip(term.get("purpose"), 600, meaning),
            "example": clip(term.get("example"), 800, ""),
            "misconception": clip(term.get("misconception"), 800, ""),
            "lesson": lesson_id,
        })
    facts = CourseFacts.model_validate({
        "version": "course-compiler.4",
        "contract": {
            "subject": subject_text,
            "level": clip(level, 60, "入门"),
            "known": known,
            "environment": clip(environment_text, 600),
            "deliverable": deliverable,
            "must_have": must_have,
            "acceptance": acceptance,
            "constraints": constraints,
            "assumptions": assumptions,
            "out_of_scope": out_of_scope,
            "minutes_per_lesson": minutes_per_lesson,
            "lessons": len(plan.get("lessons", [])),
            "route": clip(route, 60, "反推引擎"),
        },
        "plan": {
            "project": {"files": [], "interfaces": [], "formats": [], "environments": environment_specs, "plugins": []},
            "capabilities": capability_rows,
            "milestones": milestones,
            "final_checks": list(range(1, len(must_have) + 1)),
        },
        "domain": profile_payload,
        "research_hash": research_hash,
        "designs": designs,
        "terms": term_rows,
    })
    return facts
