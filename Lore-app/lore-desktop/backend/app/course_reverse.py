"""Reverse-designed course planning backed by the standalone LCE engine.

The engine starts from the final deliverable and assessment actions, derives
one observable capability per lesson, validates prerequisites and assessment
binding deterministically, and only then projects the accepted plan onto Lore
``CourseFacts``.  Model output never goes straight into course facts: every
plan must pass the engine's reverse audit, structural validation and teaching
simulation first.
"""
from __future__ import annotations

import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import lce_adapter


class ReverseError(ValueError):
    """A repairable reverse-design problem with a stable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")


class ReverseCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=40)
    action: str = Field(min_length=2, max_length=400)
    evidence: str = Field(min_length=2, max_length=500)
    final: bool = False

    @field_validator("key")
    @classmethod
    def _key_format(cls, value: str) -> str:
        value = _key(value)
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", value):
            raise ValueError("验收项 key 必须是以小写字母开头的英文、数字或短横线")
        return value

    @field_validator("action", "evidence")
    @classmethod
    def _stripped(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("验收动作与证据不能为空")
        return value


class ReverseAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str = Field(min_length=10, max_length=1400)
    evidence: str = Field(min_length=2, max_length=1400)
    failure: str = Field(min_length=2, max_length=1400)
    checks: list[ReverseCheck] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checks(self):
        if not 3 <= len(self.checks) <= 7:
            raise ValueError(f"结课实作必须包含 3 至 7 项 checks（当前 {len(self.checks)} 项）")
        keys = [item.key for item in self.checks]
        if len(set(keys)) != len(keys):
            raise ValueError("验收项 key 必须唯一")
        finals = [item.final for item in self.checks]
        if finals.count(True) != 1 or not finals[-1]:
            raise ValueError("checks 按实际操作顺序排列，只有最后一项可以且必须 final=true")
        return self


class ReverseLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n: int = Field(ge=1, le=120)
    title: str = Field(min_length=2, max_length=80)
    requires: list[int] = Field(default_factory=list, max_length=12)
    stage: str = Field(min_length=1, max_length=80)
    demo: str = Field(min_length=4, max_length=1600)
    practice: str = Field(min_length=4, max_length=1600)
    evidence: str = Field(min_length=2, max_length=800)
    recover: str = Field(default="", max_length=1600)
    assesses: list[str] = Field(default_factory=list, max_length=8)

    @field_validator("title", "stage", "demo", "practice", "evidence")
    @classmethod
    def _stripped(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("课名、阶段、示范、练习与证据不能为空")
        return value

    @field_validator("assesses")
    @classmethod
    def _assesses(cls, value: list[str]) -> list[str]:
        keys = [_key(item) for item in value if str(item).strip()]
        if len(set(keys)) != len(keys):
            raise ValueError("同一课 assesses 中有重复验收项")
        return keys


class ReverseOutline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lessons: list[ReverseLesson] = Field(min_length=1, max_length=120)


def coerce_reverse_assessment_payload(payload: Any) -> Any:
    """Normalize common shape drift before strict validation; never invent checks."""
    if not isinstance(payload, dict):
        return payload
    raw = payload.get("assessment") if isinstance(payload.get("assessment"), dict) else payload
    checks = raw.get("checks")
    if isinstance(checks, dict):
        checks = list(checks.values())
    if checks is None and isinstance(payload.get("checks"), list):
        checks = payload["checks"]
    data: dict[str, Any] = {
        "task": raw.get("task") if isinstance(raw.get("task"), str) else "",
        "evidence": raw.get("evidence") if isinstance(raw.get("evidence"), str) else "",
        "failure": raw.get("failure") if isinstance(raw.get("failure"), str) else "",
        "checks": [],
    }
    for item in checks or []:
        if not isinstance(item, dict):
            continue
        final = item.get("final")
        if isinstance(final, str):
            final = final.strip().lower() in {"true", "yes", "1", "是"}
        data["checks"].append({
            "key": _key(item.get("key", "")),
            "action": str(item.get("action") or "").strip(),
            "evidence": str(item.get("evidence") or "").strip(),
            "final": bool(final),
        })
    return data


def coerce_reverse_outline_payload(payload: Any) -> Any:
    """Normalize common shape drift before strict validation; never invent lessons."""
    if not isinstance(payload, dict):
        return payload
    raw = payload.get("outline") if isinstance(payload.get("outline"), dict) else payload
    lessons = raw.get("lessons")
    if isinstance(lessons, dict):
        lessons = list(lessons.values())
    if not isinstance(lessons, list):
        return payload
    normalized: list[dict[str, Any]] = []
    for position, lesson in enumerate(lessons, 1):
        if not isinstance(lesson, dict):
            normalized.append(lesson)
            continue
        number = lesson.get("n", lesson.get("index", lesson.get("number", position)))
        if isinstance(number, str) and re.fullmatch(r"\s*\d+\s*", number):
            number = int(number)
        requires = lesson.get("requires") or []
        if isinstance(requires, str):
            requires = [int(item) for item in re.findall(r"-?\d+", requires)]
        elif isinstance(requires, list):
            converted: list[Any] = []
            for item in requires:
                if isinstance(item, bool):
                    continue
                if isinstance(item, int):
                    converted.append(item)
                elif isinstance(item, str) and re.fullmatch(r"\s*-?\d+\s*", item):
                    converted.append(int(item))
                elif isinstance(item, dict) and str(item.get("n", "")).strip().isdigit():
                    converted.append(int(item["n"]))
            requires = converted
        else:
            requires = []
        assesses = lesson.get("assesses") or []
        if isinstance(assesses, str):
            assesses = [item for item in re.split(r"[,，、;；\s]+", assesses) if item.strip()]
        elif isinstance(assesses, list):
            keys: list[str] = []
            for item in assesses:
                if isinstance(item, str):
                    keys.append(_key(item))
                elif isinstance(item, dict) and item.get("key"):
                    keys.append(_key(item.get("key")))
            assesses = keys
        else:
            assesses = []
        normalized.append({
            "n": number,
            "title": str(lesson.get("title") or "").strip(),
            "requires": requires,
            "stage": str(lesson.get("stage") or "").strip(),
            "demo": str(lesson.get("demo") or "").strip(),
            "practice": str(lesson.get("practice") or "").strip(),
            "evidence": str(lesson.get("evidence") or "").strip(),
            "recover": str(lesson.get("recover") or "").strip(),
            "assesses": assesses,
        })
    return {"lessons": normalized}


def validate_reverse_assessment(assessment: ReverseAssessment) -> None:
    """Semantic checks beyond schema shape for the final performance task."""
    actions = [item.action for item in assessment.checks]
    if len(set(actions)) != len(actions):
        raise ReverseError("assess_checks", "各个 checks 的 action 必须互不重复，分别对应不同的验收动作")
    if assessment.task.strip() == assessment.evidence.strip():
        raise ReverseError("assess_evidence", "task 是交付任务，evidence 是核对标准，两者不能相同")
    for item in assessment.checks:
        if item.action.strip() == item.evidence.strip():
            raise ReverseError("assess_checks", f"验收项 {item.key} 的 action 与 evidence 不能相同")


def validate_reverse_outline(outline: ReverseOutline, assessment: ReverseAssessment, lessons: int) -> None:
    """Deterministic reverse audit: one capability per lesson, honest binding."""
    if len(outline.lessons) != lessons:
        raise ReverseError("outline_count", f"必须恰好 {lessons} 课，实际返回 {len(outline.lessons)} 课")
    expected = {item.key: item for item in assessment.checks}
    owners: dict[str, int] = {}
    titles: list[str] = []
    for position, lesson in enumerate(outline.lessons, 1):
        if lesson.n != position:
            raise ReverseError("outline_n", f"第 {position} 个课时的 n 必须是 {position}，课时序号必须从 1 连续递增")
        for required in lesson.requires:
            if required < 1 or required >= position:
                raise ReverseError("outline_requires", f"第 {position} 课 requires 只能引用更早的课号 1 到 {position - 1}，不能引用第 {required} 课")
        if len(set(lesson.requires)) != len(lesson.requires):
            raise ReverseError("outline_requires", f"第 {position} 课 requires 有重复课号")
        if any(required == position for required in lesson.requires):
            raise ReverseError("outline_requires", f"第 {position} 课不能依赖自己")
        titles.append(lesson.title)
        for key in lesson.assesses:
            if key not in expected:
                raise ReverseError("outline_assesses", f"第 {position} 课 assesses 引用了不存在的验收项 {key}，可用：{'、'.join(expected)}")
            if key in owners:
                raise ReverseError("outline_assesses", f"验收项 {key} 被第 {owners[key]} 课和第 {position} 课重复绑定；每个验收项全课只能绑定一次")
            owners[key] = position
    missing = [key for key in expected if key not in owners]
    if missing:
        raise ReverseError("outline_assesses", f"以下验收项没有绑定到任何课时：{'、'.join(missing)}；每个验收项必须由教会它的那一课绑定")
    finals = [item.key for item in assessment.checks if item.final]
    for key in finals:
        if owners[key] != lessons:
            raise ReverseError("outline_final", f"最终综合验收 {key} 必须绑定最后一课（第 {lessons} 课），当前绑定第 {owners[key]} 课")
    duplicates = sorted({title for title in titles if titles.count(title) > 1})
    if duplicates:
        raise ReverseError("outline_titles", "课名必须互不重复，以下课名重复：" + "、".join(duplicates[:5]))
    for position, lesson in enumerate(outline.lessons, 1):
        if not lesson.stage:
            raise ReverseError("outline_stage", f"第 {position} 课缺少阶段 stage")
        if lesson.evidence == lesson.demo or lesson.practice == lesson.demo:
            raise ReverseError("outline_practice", f"第 {position} 课的 demo、practice 与 evidence 必须是各自独立的内容")
    # Lore's curriculum gate requires every milestone after the first to carry
    # forward at least one capability taught in the immediately preceding one.
    # Catch a broken stage boundary here so the model can repair the outline
    # instead of the plan failing later at publication quality checks.
    previous_stage = ""
    stage_numbers: list[int] = []
    for position, lesson in enumerate(outline.lessons, 1):
        if not stage_numbers or lesson.stage == previous_stage:
            stage_numbers.append(position)
        else:
            if not set(lesson.requires).intersection(stage_numbers):
                raise ReverseError(
                    "outline_stage",
                    f"第 {position} 课是阶段「{lesson.stage}」的第一课，requires 必须包含上一阶段"
                    f"（第 {stage_numbers[0]}–{stage_numbers[-1]} 课，阶段「{previous_stage}」）中至少一课，"
                    f"以承接上一阶段教授的能力（例如 {stage_numbers[-1]}）",
                )
            stage_numbers = [position]
        previous_stage = lesson.stage
    # The engine derives its dependency closure from the final assessment
    # targets (the lessons owning final checks, i.e. the last lesson). Any
    # lesson outside that closure would be silently dropped, so every lesson
    # must lie on a ``requires`` path leading to the last lesson.
    by_number = {lesson.n: lesson for lesson in outline.lessons}
    reachable: set[int] = set()
    pending = [lessons]
    while pending:
        number = pending.pop()
        for required in by_number[number].requires:
            if required not in reachable:
                reachable.add(required)
                pending.append(required)
    floating = [number for number in range(1, lessons) if number not in reachable]
    if floating:
        labels = "、".join(f"第 {number} 课" for number in floating[:8])
        raise ReverseError(
            "outline_requires",
            f"以下课时没有被最后一课（第 {lessons} 课）通过 requires 链依赖，最终验收无法覆盖它们：{labels}；"
            f"请调整 requires，让后续课时逐步把这些课纳入前置链（例如让第 N 课 requires 包含第 N-1 课，"
            f"或让后续课直接 requires 这些课），使每课都沿 requires 链通向第 {lessons} 课。",
        )


def compile_reverse(
    assessment: ReverseAssessment,
    outline: ReverseOutline,
    contract: Any,
    *,
    lessons: int | None = None,
) -> dict[str, Any]:
    """Bind assessment checks to lessons and compile a validated LCE plan.

    Returns ``{"plan": plan_dict, "report": evaluation_dict}``.  Raises
    :class:`ReverseError` when the engine's reverse audit or evaluation fails.
    """
    total = int(lessons or getattr(contract, "lessons", None) or len(outline.lessons))
    validate_reverse_assessment(assessment)
    validate_reverse_outline(outline, assessment, total)
    owner = {key: lesson.n for lesson in outline.lessons for key in lesson.assesses}
    requirements = [
        {"id": f"requirement.{item.key}", "action": item.action, "evidence": item.evidence}
        for item in assessment.checks
    ]
    ordered_checks = sorted(assessment.checks, key=lambda item: (owner[item.key], assessment.checks.index(item)))
    steps = [
        {
            "id": f"step.{item.key}",
            "action": item.action,
            "evidence": item.evidence,
            "capability": f"cap.{owner[item.key]}",
            "covers": [f"requirement.{item.key}"],
        }
        for item in ordered_checks
    ]
    minutes = int(getattr(contract, "minutes_per_lesson", 40) or 40)
    capabilities = []
    for lesson in outline.lessons:
        capabilities.append({
            "id": f"cap.{lesson.n}",
            "title": lesson.title,
            "requires": [f"cap.{required}" for required in sorted(lesson.requires)],
            "covers": [f"requirement.{key}" for key in lesson.assesses],
            "milestone": lesson.stage,
            "demo": lesson.demo,
            "practice": lesson.practice,
            "evidence": lesson.evidence,
            "recover": lesson.recover or "回看本课示范，定位第一个与预期不一致的步骤，修正后重新完成本课实操。",
            "minutes": minutes,
        })
    request = {
        "goal": getattr(contract, "deliverable", "") or getattr(contract, "subject", "课程目标"),
        "learner": {"background": "；".join(getattr(contract, "known", []) or []) or getattr(contract, "level", "入门"), "skills": {}},
        "lessons": total,
        "session_minutes": minutes,
        "minutes": total * minutes,
        "sequence": [f"cap.{index}" for index in range(1, total + 1)],
        "assessment": {
            "task": assessment.task,
            "evidence": assessment.evidence,
            "failure": assessment.failure,
            "targets": [f"cap.{owner[item.key]}" for item in assessment.checks if item.final],
            "requirements": requirements,
            "steps": steps,
        },
        "capabilities": capabilities,
        "terms": [],
        "environments": [],
    }
    plan = lce_adapter.design_curriculum(request)
    report = lce_adapter.validate_curriculum(plan)
    if not report.get("passed"):
        codes = "、".join(dict.fromkeys(str(item.get("code")) for item in report.get("findings", [])))
        details = "；".join(dict.fromkeys(
            str(item.get("detail")) for item in report.get("findings", []) if item.get("detail")
        ))
        raise ReverseError(
            "engine_reject",
            f"反推引擎校验未通过：{codes or '未知问题'}" + (f"（{details[:600]}）" if details else ""),
        )
    return {"plan": plan, "request": request, "report": report}


def build_facts(
    compiled: dict[str, Any],
    contract: Any,
    *,
    domain: Any = None,
    research_hash: str = "",
    route: str = "反推引擎",
) -> Any:
    """Project a compiled LCE plan onto Lore ``CourseFacts`` with the user's contract."""
    facts = lce_adapter.facts_from_plan(
        compiled["plan"],
        subject=contract.subject,
        level=contract.level,
        route=route,
        contract=contract,
        domain=domain,
        research_hash=research_hash,
    )
    return facts


async def reverse_plan(
    run,
    provider,
    contract: Any,
    domain: Any,
    research_hash: str,
    research_context: dict[str, Any] | None = None,
    update=None,
    emit=None,
) -> Any:
    """Ask the model for assessment + roadmap, then deterministically validate and project."""
    update = update or (lambda *_args, **_kwargs: None)
    research_context = research_context or {}

    async def emit_event(**payload: Any) -> None:
        if emit is not None:
            result = emit(**payload)
            if hasattr(result, "__await__"):
                await result

    async def call_role(role: str, data: dict[str, Any], schema, validate, repair_rule: str):
        from . import course_runtime as runtime_module

        await emit_event(type="role_start", role=role, name={"reverse_assess": "结课实作", "reverse_outline": "反推大纲"}.get(role, role))
        try:
            return await run.call(
                provider,
                role,
                data,
                schema,
                validate,
                max_repair_attempts=2,
                repair_rule=repair_rule,
                stop_on_duplicate_failure=True,
            )
        finally:
            await emit_event(type="role_end", role=role)

    def validate_assessment(value: ReverseAssessment) -> None:
        validate_reverse_assessment(value)

    await emit_event(stage="出题", status="start", message="从结课实作与验收证据反推能力起点")
    update("反推结课实作与验收证据")
    stage_task = await call_role(
        "reverse_assess",
        {
            "goal": contract.deliverable,
            "contract": contract.model_dump(),
            "domain": domain.model_dump() if hasattr(domain, "model_dump") else domain,
            "lessons": contract.lessons,
            "knowledge_hash": research_hash,
            "research": research_context,
        },
        ReverseAssessment,
        validate_assessment,
        "按 schema 返回 task、evidence、failure 与 3 至 7 项 checks；"
        "checks 按实际操作顺序排列，key 唯一，只有最后一项 final=true；"
        "验收动作必须可观察、可由材料核对，覆盖学习契约的必备要求与关键边界，不新增未提供环境。",
    )
    await emit_event(stage="出题", status="done", tasks=len(stage_task.checks))

    def validate_outline(value: ReverseOutline) -> None:
        validate_reverse_outline(value, stage_task, int(contract.lessons or 0))

    await emit_event(stage="讲解", status="start", message="由验收动作反推逐课能力路线")
    update(f"反推 {contract.lessons} 课能力路线与先修依赖")
    outline = await call_role(
        "reverse_outline",
        {
            "goal": contract.deliverable,
            "contract": contract.model_dump(),
            "assessment": stage_task.model_dump(),
            "domain": domain.model_dump() if hasattr(domain, "model_dump") else domain,
            "lessons": contract.lessons,
            "minutes_per_lesson": contract.minutes_per_lesson,
            "knowledge_hash": research_hash,
            "research": research_context,
        },
        ReverseOutline,
        validate_outline,
        f"必须恰好返回 {contract.lessons} 课，n 从 1 连续递增；"
        "每课一个可观察的新能力，requires 只填更早课号；"
        "assesses 只填 assessment.checks 的 key，每个 key 全课恰好一次，final 项必须由最后一课绑定；"
        "同一阶段 stage 名称一致，不同阶段可重复；每个新阶段第一课的 requires 必须至少包含上一阶段的一课；"
        "每课补齐 demo、practice、evidence、recover。",
    )
    compiled = compile_reverse(stage_task, outline, contract, lessons=int(contract.lessons or 0))
    await emit_event(stage="讲解", status="done", lessons=len(outline.lessons), milestones=len({item.stage for item in outline.lessons}))
    return compiled, stage_task, outline


async def plan_with_engine(run, provider, contract, domain, *, research_hash: str = "",
                           research_context: dict[str, Any] | None = None, update=None, emit=None):
    """Full reverse-planning step returning validated Lore ``CourseFacts``."""
    compiled, _assessment, _outline = await reverse_plan(
        run, provider, contract, domain, research_hash,
        research_context=research_context, update=update, emit=emit
    )
    facts = build_facts(compiled, contract, domain=domain, research_hash=research_hash)
    return facts, compiled
