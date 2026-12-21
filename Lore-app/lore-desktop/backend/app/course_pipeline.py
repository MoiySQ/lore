"""One writer for approved plans and lessons. All agents return typed proposals."""
from __future__ import annotations

import asyncio
from pathlib import Path
import re

from fastapi import HTTPException

from . import course_research, curriculum_store as cs, llm, plugins, course_validation_runtime
from . import course_compiler as cc
from .course_facts import (
    CourseFacts,
    LearningContract,
    MilestonePlan,
    Proposal,
    digest,
    domain_profile,
    load,
)
from .course_runtime import ProposalRejected, Run, current
from .device_context import system_information, teaching_context


async def parallel(*requests):
    # Let valid siblings finish and enter their cache even when another proposal fails.
    results = await asyncio.gather(*requests, return_exceptions=True)
    for result in results:
        if isinstance(result, BaseException):
            raise result
    return results


async def plan(intent, slug, provider, update, check):
    from .course_gates import plan_quality, run_curriculum_gate
    from .course_planning import PlanningStrategy
    run = current.get() or Run(check=check)
    device = system_information()
    research = await course_research.find(intent.goal, enabled=intent.web_search)
    research.device = device
    update("整理学习契约与验收目标")
    def validate_contract(value):
        value.validate_goal(intent.goal)

    contract = intent.contract or await run.call(provider, "contract", dict(
        goal=intent.goal, level=intent.level, device=teaching_context(device)), LearningContract, validate_contract)
    validate_contract(contract)
    if intent.level != "自动判断":
        contract.level = intent.level
    strategy = PlanningStrategy.select(intent, contract)
    contract.route = strategy.depth
    domain = domain_profile(f"{intent.goal} {contract.subject} {contract.deliverable}")
    research_hash = research.evidence_hash()
    run.report(contract=contract.model_dump(), domain=domain.model_dump(),
               research_sources=len(research.sources), research_evidence=len(research.evidence_chunks))
    roles = strategy.roles
    run.report(planning_strategy="staged" if (strategy.count or 0) > 12 else "parallel" if roles else "direct")
    if roles:
        update("并行分析作品、学科前置和教学跨度")
    candidate_limit = min(strategy.candidate_limit, 10)
    data = dict(contract=contract, domain=domain, research=research.model_context(),
                candidate_limit=candidate_limit,
                proposal_rule=f"最多提出 {candidate_limit} 项本角色不可缺少的能力，名称和证据简洁，避免同义重复。")

    def validate_proposal(proposal):
        if len(proposal.capabilities) > candidate_limit:
            raise ValueError(f"能力候选不得超过 {candidate_limit} 项")

    proposals = await parallel(*(run.call(provider, role, data, Proposal, validate_proposal) for role in roles))
    candidates = {}
    for proposal in proposals:
        for card in proposal.capabilities:
            candidates.setdefault(card.name.casefold().replace(" ", ""), card)
    count = strategy.lesson_count(max(len(candidates), len(contract.must_have)))
    contract = contract.model_copy(update={"lessons": count})
    run.report(contract=contract.model_dump(), proposals=sum(len(p.capabilities) for p in proposals))
    update(f"合并能力依赖与交付标准 · {count} 课")

    def validate(plan):
        CourseFacts(contract=contract, plan=plan, domain=domain, research_hash=research_hash)

    if count > 12:
        from .course_stages import plan_stages
        run.report(planning_strategy="staged")
        model_plan = await plan_stages(run, provider, contract, domain, candidates.values(), update,
                                       research=data["research"])
    else:
        try:
            model_plan = await _single_plan(run, provider, contract, domain, candidates, data, roles, validate)
        except ProposalRejected:
            # A short course has one compact plan contract. If that contract
            # still fails its bounded repair attempt, surface the failure
            # instead of launching the much more expensive staged planner.
            # Staged recovery is reserved for long-course planning where the
            # roadmap can materially reduce scope and repair cost.
            if count <= 12:
                raise
            from .course_stages import plan_stages
            run.report(planning_strategy="staged_recovery")
            model_plan = await plan_stages(run, provider, contract, domain, candidates.values(), update,
                                           research=data["research"])
    facts = CourseFacts(contract=contract, plan=model_plan, domain=domain, research_hash=research_hash)
    quality = plan_quality(facts)
    run.report(plan_quality=quality)
    if quality["problems"]:
        raise HTTPException(422, "课程事实质量校验未通过 " + quality["problems"][0]["message"])
    if errors := await run_curriculum_gate(facts.curriculum(enriched=True)):
        raise HTTPException(422, "课程图校验未通过 " + str(errors[0]["message"])[:200])
    check()
    summary = cs.create_subject(contract.subject, slug, contract.deliverable,
                                research=research, facts=facts)
    if summary is None:
        raise HTTPException(409, "课程目录已存在")
    run.report(planning_requests=run.stats["requests"], milestones=len(model_plan.milestones))
    return {"summary": summary, "curriculum": facts.curriculum(enriched=True)}


async def _single_plan(run, provider, contract, domain, candidates, data, roles, validate):
    count = contract.lessons
    slots = {}
    if count <= 5:
        slots = dict(short_course=("把候选合并为每课一项综合能力，每项可覆盖多个需求。依次使用下面的能力 ID，"
                                   "requires 从 allowed_requires 中选择实际需要的子集。每个课位只能有一课。"),
                     slots=[dict(lesson=i, teaches=[f"cap.{i}"], allowed_requires=[f"cap.{j}" for j in range(1, i)])
                            for i in range(1, count + 1)])
    inputs = (dict(candidates=list(candidates.values())) if roles else dict(
        research=data["research"],
        analysis="从最终交付倒推能力，结合起点补足前置技能、易错边界和迁移练习，直接制定短课计划。"))
    return await run.call(provider, "plan", dict(contract=contract, domain=domain, **inputs,
                                 **slots,
                                 planning_rule=(f"所有里程碑合计必须恰好 {count} 课。先确定课序，再分配能力，每课可教授多项相互独立的能力。"
                                                "每个 milestone 的 lessons 都是必填的对象数组，不能省略、不能返回空数组，"
                                                "不能把课时数量写成整数或字符串；"
                                                f"最终 lessons 数量必须恰好为 {count}。每个 lesson 必须包含 title、goal、teaches，"
                                                "teaches 只能引用 capabilities 中真实存在的 ID，每项能力只能在一个 lesson 中教授。"
                                                "每项能力恰好教授一次。requires 只能引用严格更早课时教授的能力，禁止同课依赖。"
                                                "若依赖链过长，合并紧密相关的能力并保留需求覆盖和验收。"
                                                "仅当课程确实需要可运行的练习环境时，在 project.environments 声明环境，并在对应课时 environments 引用。"
                                                "可运行环境为 web_lab、python_runtime、node_runtime、data_workspace。"
                                                "web_lab 选择 web_request、web_access_control、web_forms 模板，分别用于请求、权限和表单实验。"
                                                "环境使用 environment-orchestrator 和 project-scaffolder。禁止指定真实 URL、绝对路径或命令。"
                                                + plugins.planning_rule()
                                                + "除非用户明确要求，短课程使用一个综合里程碑，长课程按独立作品阶段安排里程碑。"),
                                 requirements={str(i): v for i, v in enumerate(contract.must_have, 1)}),
                                 MilestonePlan, validate, max_repair_attempts=1,
                                 repair_rule=(f"合计恰好 {count} 课，可调换课序、合并相关能力或拆分课时。"
                                              f"补齐每个 milestone 的 lessons 数组，所有 milestone 合计必须恰好 {count} 个 lesson，"
                                              "lessons 必须是对象数组，不能用整数、字符串或课时数量代替，"
                                              "不得返回空 lessons，也不得用泛化标题代替真实课时。"
                                              "逐项检查 requires 的授课序号严格小于当前课序号，禁止同课依赖和环。"
                                              "保留项目接口和格式，covers 和 final_checks 均完整覆盖所有需求。"),
                                 stop_on_duplicate_failure=True)


def previous_signal(slug, index, rows):
    if index <= 1:
        return {}
    from .learning_activity import bank, lesson_signal
    key = rows[index-2]["id"]
    version, items = bank(slug, key)
    result = lesson_signal(slug, key, version, items)
    return {k: result[k] for k in ("mode", "independent", "weak")} if result["attempts"] else {}


async def design(base: Path, slug, node_id, provider, emit, *, regenerate=False):
    facts = load(base)
    if not facts:
        raise HTTPException(422, "课程事实模型缺失，无法生成课时。请从 AI 开课重新创建课程。")
    rows = facts.outlines()
    index = next((r["sequence"] for r in rows if r["id"] == node_id), None)
    if not index:
        raise HTTPException(404, "找不到课时规格")
    if any(not cc.verified(base, r["sequence"], r["id"], facts, outlines=rows) for r in rows[:index-1]):
        raise HTTPException(409, "请先补齐此前课时的已验证材料。")
    if not regenerate and cc.verified(base, index, node_id, facts, outlines=rows):
        await emit({"event": "done", "artifacts": [
            path for path in cc.paths(index, node_id) if (base / path).is_file()
        ]})
        return
    run = current.get() or Run()
    role_count = 0

    async def call(role, *args, **kwargs):
        nonlocal role_count
        role_count += 1
        role_id = f"{role}:{role_count}"
        names = {"activities": "出题", "explain": "原理讲解", "example": "示例",
                 "review": "质量复核"}
        await emit(dict(event="role_start", role_id=role_id, role=names[role],
                        execution_mode="single_call"))
        try:
            result = await run.call(provider, role, *args, **kwargs)
        except Exception:
            await emit(dict(event="role_end", role_id=role_id, status="error"))
            raise
        await emit(dict(event="role_end", role_id=role_id, status="done"))
        return result

    scope = facts.scope(index, outlines=rows)
    research = course_research.load(base)
    research_context = research.model_context() if research and research.evidence_hash() == facts.research_hash else {}
    signal = previous_signal(slug, index, rows)
    data = dict(scope=scope, signal=signal, research=research_context,
                assessment_required=scope["lesson"]["checkpoint"] is not None,
                assessment_rule=("assessment 必须提供独立验收任务。" if scope["lesson"]["checkpoint"]
                                 else "assessment 必须为 JSON null，本课不是里程碑末课。"),
                grading=(
        "apply 是快速结果题，只比较文本，使用固定且完整的输入和明确规则。通常只考一至三个可直接复核的"
        "数字、代码运行输出、短标签或有序列表。禁止把解释、需求访谈结论、设计取舍、待确认规则、"
        "自由描述或一句自然语言作为精确匹配答案。即便本课目标是设计或需求分析，也可以给定一个"
        "规则已确定的小样本，只考其中可观察的具体结果；开放设计证据放在 assessment。"
        "apply.instruction 只写操作目标和步骤，不写提交格式。outputs 每项定义一个有唯一答案的字段，"
        "meaning 明确取值来源、单位、排序等判定口径；编译器统一生成提交格式和答案。"
        "先核算样本再填写 outputs，解析只给最终依据，不要写自我修正或试算过程。"
        "单字段只提交 value，多字段按 outputs 顺序每行 name=value；参考实现须产生这些结果。"
        "只有一个有限数值且题目明确允许绝对误差时，可使用 tolerance_result 并给出正数 tolerance。"
        "assessment 的每项证据必须有对应操作和可观察结果，使用已知与当前可用的能力。"
        "需要学习者确认的设计决定按其证据评估，不预设唯一的政策或文字结论。"
        "assessment.instruction 只写作品要求与验证步骤，提交作品证据的说明由编译器生成。"
        "不要精确比对整段代码、网页、排版或自由创作。assessment 才按作品证据逐项验收。"
        "所有任务必须与本课目标、已知技能和环境一致，不额外增加工具、接口或前置要求。"))
    await emit(dict(event="stage", stage="出题", status="start"))
    run.report(lesson=node_id, signal=signal)
    # Commit the task definitions once. Parallel writers receive only the approved inputs.
    activities = await call("activities", data, cc.Activities,
                                lambda a: a.validate_for(scope), fresh=regenerate)
    revisions = []
    reviews = []

    async def inspect(objects, *, prior=None, review_fields=None,
                      max_repair_attempts=2, retry_transport=True):
        review_scope = {k: v for k, v in scope.items() if k not in {"research_hash", "template", "minutes"}}
        field_rule = ""
        evidence_sources = {}
        if review_fields:
            field_rule = (
                "本轮只检查 review_fields 指定的字段。field 必须从指定字段中选择，"
                "evidence 必须是该字段值中的一个连续原文片段。"
            )
            for target, fields in review_fields.items():
                value = objects.get(target)
                for field in fields:
                    if isinstance(value, dict):
                        field_value = value.get(field)
                    else:
                        field_value = getattr(value, field, None)
                    evidence_sources[f"{target}.{field}"] = cc.canonical(field_value)
        result = await call("review", dict(
            scope=review_scope, **objects, review_targets=[target for target in objects if target != "tasks"],
            review_fields=review_fields or {},
            evidence_sources=evidence_sources,
            prior_findings=prior or [],
            rubric="仅检查 review_targets 指定对象中的可复现错误。逐项核对题目是否有唯一明确的判定口径，"
                   "参考实现是否有对应输出，独立验收是否符合本课已教及已知能力。"
                   "只对明确的错答案、无法根据材料求得的精确答案、不能运行的必需操作或真实矛盾阻断。"
                   "仅按题面给定样本和约束判断，不要求覆盖未出现的边界情形或为开放设计确定唯一政策。"
                   "评估开放证据时允许多种合理设计及对缺失信息的明确说明。"
                   "同名人物、项目等非答案信息的重复不构成阻断。允许多种正确实现。"
                   "field 指向对象的具体字段，evidence 只引用该字段中一个连续原文片段。"
                   '数值可引用原始 JSON 片段，例如 "correct":1 或 "name":"总数","value":"2"。'
                   "找不到证据则仅作为建议。复审仅核对 prior_findings 及被修订字段实际引入的错误；"
                   "不要拓展任务或新增验收标准。已消除原错误即通过。issue 和 fix 各不超过120字。"
                   "最多报告6项有证据的问题，无问题返回空数组。" + field_rule),
            cc.Review, lambda review: review.grounded(objects), fresh=regenerate,
            max_repair_attempts=max_repair_attempts,
            repair_rule="阻断证据只取目标字段中一个字符串内的连续原文，不拼接字段、不加省略号或解释。请逐字核对。",
            retry_transport=retry_transport)
        def evidence_matches(finding):
            source = objects.get(finding.target)
            if source is None:
                return False
            value = source.get(finding.field) if isinstance(source, dict) else getattr(source, finding.field, None)
            if value is None:
                return False
            text = cc.canonical(value)
            evidence = str(finding.evidence or "")
            compact = lambda item: re.sub(r"\s+", "", str(item))
            return evidence in text or compact(evidence) in compact(text)

        # A reviewer can identify a plausible issue while quoting a paraphrase
        # instead of the source text. Keep that information as a non-blocking
        # suggestion so a provider's citation mistake cannot discard an
        # otherwise valid lesson. Genuine blockers still require exact evidence.
        normalized_findings = [
            finding.model_copy(update={"blocking": False})
            if finding.blocking and not evidence_matches(finding) else finding
            for finding in result.findings
        ]
        result = cc.Review(findings=normalized_findings)
        run.report(findings=[f.model_dump() for f in result.findings])
        return result

    async def reviewed(objects, *, prior=None):
        """Use one broad review when grounded, then split on evidence failure.

        A malformed or ungrounded combined review is a provider compatibility
        problem. It must not be treated as a clean review and it must not burn
        multiple identical retries. Split the exact same targets into strict
        reviews so each finding has a small, unambiguous evidence surface.
        """
        try:
            # Reviews are the last quality gate. A relay 5xx on the broad
            # payload is usually a payload/timeout compatibility issue, so
            # retrying the identical request only duplicates cost and delay.
            # Fail fast and let the evidence-preserving split reviews handle
            # the same objects with smaller payloads.
            return await inspect(objects, prior=prior, max_repair_attempts=0,
                                 retry_transport=False)
        except HTTPException as exc:
            # Some OpenAI-compatible relays return a gateway 502 for the
            # combined review payload even though the lesson objects are
            # valid. Retry with the same evidence contract split into smaller
            # review surfaces. Other HTTP failures remain fatal.
            if not isinstance(exc, ProposalRejected) and (
                exc.status_code != 502 or "review 请求失败" not in str(exc.detail)
            ):
                raise
            findings = []
            error_text = str(exc.detail)
            requested = {}
            for target, field in re.findall(
                r"\b(explain|example|activities)\.(quick|apply|challenge|assessment|title|body|uses)\b",
                error_text,
            ):
                requested.setdefault(target, []).append(field)
            if not requested:
                for target in ("activities", "explain", "example"):
                    if target not in objects:
                        continue
                    fields = (
                        ("quick", "apply", "challenge", "assessment")
                        if target == "activities" else ("title", "body", "uses")
                    )
                    requested[target] = [
                        field for field in fields
                        if getattr(objects[target], field, None) is not None
                    ]
            for target, fields in requested.items():
                if target not in objects:
                    continue
                source = objects[target]
                narrow = {
                    target: {
                        field: (
                            source.get(field) if isinstance(source, dict)
                            else getattr(source, field)
                        )
                        for field in dict.fromkeys(fields)
                        if (
                            source.get(field) if isinstance(source, dict)
                            else getattr(source, field, None)
                        ) is not None
                    }
                }
                if target != "activities" and "tasks" in objects:
                    narrow["tasks"] = objects["tasks"]
                if not narrow[target]:
                    continue
                split = await inspect(
                    narrow,
                    prior=prior,
                    review_fields={target: list(narrow[target])},
                    max_repair_attempts=1,
                    retry_transport=False,
                )
                findings.extend(split.findings)
            if not findings and not requested:
                raise
            # A split review can produce more findings than one review call.
            # Preserve blockers first so publication cannot hide an error.
            findings.sort(key=lambda finding: not finding.blocking)
            if len(findings) > 6 and findings[6].blocking:
                raise HTTPException(422, "课时存在多项阻断问题，请修订后重新检查。")
            return cc.Review(findings=findings[:6])

    async def fix_activities(tasks, findings):
        fields = {f.field for f in findings}
        def merge(revised):
            merged = tasks.model_copy(update={field: getattr(revised, field) for field in fields})
            merged.validate_for(scope)
            return merged
        revised = await call("activities", dict(
            data, original=tasks, repair=findings, revise_only=sorted(fields),
            repair_rule="只修订指定字段，保留其他题目和独立验收的所有约定。"),
            cc.Activities, lambda updated: merge(updated), fresh=regenerate)
        return merge(revised)

    # Freeze the activity object before the two teaching writers see it, so a
    # correction to an answer never invalidates a completed lesson section.
    # Structural checks run locally here. Semantic review is intentionally
    # deferred to the single combined review below. This removes one fixed
    # model round per lesson while keeping the same blocking review contract.
    await emit(dict(event="lesson_section", label="核对练习与验收的可执行性"))
    activities.validate_for(scope)
    await emit(dict(event="stage", stage="出题", status="done"))

    def directions(tasks):
        # The two writers need the same constraints, but never the answer key.
        return dict(scope=scope, signal=signal, research=research_context,
                    uses_rule="uses 直接复制 required_ids；如确有必要，可额外引用 optional_ids。禁止翻译、转义或新建能力 ID。",
                    required_ids=scope["lesson"]["teaches"],
                    optional_ids=[c.id for c in scope["capabilities"] if c.id not in scope["lesson"]["teaches"]],
                    teaching_rule="下列任务说明是唯一的交付约定。先示范完成任务所需的每个新操作，使用另一个样本，保持格式和步骤一致。"
                                  "不得为任务新增限制；明确区分通用做法与任务规定。"
                                  "遵守原理与示例各自的角色，不把练习材料或答案写入课文。",
                    tasks=[dict(instruction=tasks.apply.instruction, fixture=tasks.apply.fixture,
                                output_fields=[f.model_dump(exclude={"value"}) for f in tasks.apply.outputs])]
                          + ([tasks.assessment.model_dump(include={"instruction", "fixture"})] if tasks.assessment else []),
                    questions=[tasks.quick.question, tasks.challenge.question])

    section_data = directions(activities)
    await emit(dict(event="stage", stage="讲解", status="start"))
    await emit(dict(event="lesson_section", label="分块编写原理和示例"))

    def check_section(section):
        section.validate_for(scope)
        if set(scope["lesson"]["teaches"]) - set(section.uses):
            raise ValueError(f'uses 须完整包含 {scope["lesson"]["teaches"]}')

    parts = ("explain", "example")
    sections = await parallel(*(call(role, section_data, cc.Section, check_section,
                                         fresh=regenerate) for role in parts))
    objects = dict(zip(parts, sections))
    if objects["explain"].title.strip() == objects["example"].title.strip():
        objects["example"] = objects["example"].model_copy(
            update={"title": f"{objects['example'].title.strip()} · 操作示例"}
        )
    await emit(dict(event="stage", stage="讲解", status="done"))
    await emit(dict(event="stage", stage="检查", status="start"))
    objects = {"activities": activities, **objects}
    review = await reviewed(objects | {"tasks": directions(activities)["tasks"]})
    blocked = [f for f in review.findings if f.blocking]
    repair_round = 0
    while blocked and repair_round < 2:
        repair_round += 1
        revisions.extend(blocked)
        run.report(revisions=run.stats["revisions"] + len({f.target for f in blocked}),
                   repairs=[f.model_dump() for f in blocked])
        await emit(dict(event="retry", code="local_revision"))
        repairs = sorted({f.target for f in blocked})
        # The activity specification is the source of truth for both sections.
        # Repair it before writing any dependent section and review both
        # unchanged and changed sections against the new task definitions.
        if "activities" in repairs:
            activities = await fix_activities(activities, [f for f in blocked if f.target == "activities"])
            objects["activities"] = activities

        async def fix_section(target):
            target_findings = [f for f in blocked if f.target == target]
            return target, await call(target, dict(directions(activities),
                original=objects[target], repair=target_findings,
                revise_only=target,
                repair_rule="只修订指出的字段。对涉及事实、计算、代码行为或示例的意见，"
                            "先按题面输入逐步重算，再同步改写解释和示例，确保二者描述同一结果；"
                            "不得保留已指出的矛盾，也不得引入新的规则或前置要求。"),
                cc.Section, check_section, fresh=regenerate)
        updates = await parallel(*(fix_section(target) for target in repairs if target != "activities"))
        objects.update(updates)
        if objects["explain"].title.strip() == objects["example"].title.strip():
            objects["example"] = objects["example"].model_copy(
                update={"title": f"{objects['example'].title.strip()} · 操作示例"}
            )
        activities = objects["activities"]
        review_targets = objects if "activities" in repairs else {target: objects[target] for target in repairs}
        review = await reviewed(review_targets |
                                {"tasks": directions(activities)["tasks"]}, prior=blocked)
        blocked = [f for f in review.findings if f.blocking]
    if blocked:
        finding = blocked[0]
        raise HTTPException(422, f"{node_id} · {finding.target} 复审未通过。{finding.fix}")
    reviews.extend(review.findings)
    await emit(dict(event="stage", stage="检查", status="done"))
    spec = cc.LessonSpec(id=node_id, source_hash=digest(scope), **objects,
                         review=cc.Review(findings=reviews[:6]), revisions=revisions)
    if run.check:
        run.check()
    validation = course_validation_runtime.validate_lesson_spec(
        base, facts.contract.subject, node_id, spec,
    )
    validation_status = "passed" if validation.status == "passed" else (
        "failed" if validation.status in {"failed", "blocked"} else "partial"
    )
    execution_status = validation.execution_status
    lesson_checks = [
        {"id": "structure", "title": "结构与编译核验", "status": "passed"},
        {"id": "coverage", "title": "能力引用与验收覆盖", "status": "passed"},
        {"id": "facts", "title": "课时事实与语义复核", "status": "passed"},
        {"id": "exercises", "title": "练习结构、答案与语义复核", "status": "passed"},
        {"id": "examples", "title": "示例语法（支持的语言）与语义复核", "status": "passed"},
        {"id": "execution", "title": "示例代码独立执行", "status": execution_status},
    ]
    run.report(lesson_quality={
        "node_id": node_id,
        "status": validation_status,
        "validation_run_id": validation.id,
        "checks": lesson_checks,
    })
    if validation.status in {"failed", "blocked"}:
        detail = next((item.error for item in validation.evidence if item.error), "示例验证未通过")
        raise HTTPException(422, f"{node_id} · 课件示例验证未通过。{detail}")
    await emit(dict(event="stage", stage="编译", status="start"))
    try:
        await cc.publish(base, facts, index, spec)
    except ValueError as exc:
        raise HTTPException(422, f"{node_id} 编译失败。{str(exc)[:300]}") from None
    await emit(dict(event="stage", stage="编译", status="done"))
    await emit(dict(event="done", artifacts=list(cc.paths(index, node_id))))
