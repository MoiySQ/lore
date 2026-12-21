"""Bounded planning for long courses. Each validated stage is independently reusable."""
from __future__ import annotations

from pydantic import Field, StrictInt
from .plugin_contracts import EmbeddedPlugin
from . import plugins

from .course_facts import (
    Capability, CapabilityType, Fact, Key, Lesson, Milestone, MilestonePlan,
    ProjectContract, Text, VerificationMode, indexed,
)


class StageBrief(Fact):
    deliverable: Text
    evidence: list[Text] = Field(min_length=2)
    variant: Text
    covers: list[StrictInt] = Field(min_length=1)


class Roadmap(Fact):
    project: ProjectContract
    stages: list[StageBrief] = Field(min_length=1, max_length=12)
    final_checks: list[StrictInt]

    def check(self, sizes, requirements):
        if len(self.stages) != len(sizes):
            raise ValueError(f"必须提供 {len(sizes)} 个阶段，每阶段课数依次为 {sizes}")
        indexed(self.project.interfaces)
        indexed(self.project.formats)
        for stage in self.stages:
            if len(stage.covers) != len(set(stage.covers)):
                raise ValueError("阶段需求编号重复")
            if len(set(stage.evidence)) < 2:
                raise ValueError("每阶段至少提供两项不同的验收证据")
        covered = {n for stage in self.stages for n in stage.covers}
        final_checks = set(self.final_checks)
        if len(self.final_checks) != len(requirements) or final_checks != requirements or covered != requirements:
            missing = sorted(requirements - covered)
            extra = sorted(covered - requirements)
            final_missing = sorted(requirements - final_checks)
            final_extra = sorted(final_checks - requirements)
            raise ValueError(
                "阶段与最终验收必须覆盖全部需求 "
                f"{sorted(requirements)}；阶段覆盖={sorted(covered)}，缺少={missing}，多余={extra}；"
                f"final_checks 缺少={final_missing}，多余={final_extra}"
            )


class PlannedLesson(Fact):
    title: Text
    goal: Text
    name: Text
    requires: list[StrictInt]
    evidence: Text
    transfer: Text
    covers: list[StrictInt]
    kind: CapabilityType
    verification: VerificationMode
    interfaces: list[Key] = Field(default_factory=list)
    formats: list[Key] = Field(default_factory=list)
    environments: list[Key] = Field(default_factory=list)
    embedded_tools: list[EmbeddedPlugin] = Field(default_factory=list, max_length=4)


class StageLessons(Fact):
    lessons: list[PlannedLesson] = Field(min_length=1, max_length=10)

    def check(self, data):
        start, size = data["start"], data["size"]
        if len(self.lessons) != size:
            raise ValueError(f"本阶段必须恰好 {size} 课，实际 {len(self.lessons)} 课")
        titles = {item["title"] for item in data["previous"]}
        prior = data.get("previous_stage_numbers")
        if prior and not set(self.lessons[0].requires).intersection(prior):
            raise ValueError(f"阶段首课必须实际承接上一阶段的能力，requires 至少引用 {prior} 之一")
        project = data["project"]
        interfaces, formats = indexed(project.interfaces), indexed(project.formats)
        environments = indexed(project.environments)
        for seq, row in enumerate(self.lessons, start):
            if row.title in titles:
                raise ValueError(f"重复课名 {row.title}")
            titles.add(row.title)
            if any(not 1 <= n < seq for n in row.requires):
                raise ValueError(f"第 {seq} 课只能依赖序号更小的课")
            if len(set(row.requires)) != len(row.requires) or len(set(row.covers)) != len(row.covers):
                raise ValueError(f"第 {seq} 课存在重复依赖或需求编号")
            unknown_interfaces = sorted(set(row.interfaces) - interfaces.keys())
            unknown_formats = sorted(set(row.formats) - formats.keys())
            if unknown_interfaces or unknown_formats:
                raise ValueError(
                    f"第 {seq} 课引用了未声明的项目契约："
                    f"interfaces={unknown_interfaces}，formats={unknown_formats}；"
                    f"允许 interfaces={sorted(interfaces)}，formats={sorted(formats)}"
                )
            unknown_environments = sorted(set(row.environments) - environments.keys())
            if unknown_environments:
                raise ValueError(
                    f"第 {seq} 课引用了未声明的课程环境：{unknown_environments}；"
                    f"允许 environments={sorted(environments)}"
                )
            row_card(seq, row)
            Lesson(title=row.title, goal=row.goal, teaches=[f"cap.{seq}"],
                   environments=row.environments, embedded_tools=row.embedded_tools)
        expected = data.get("batch_covers", data["brief"].covers)
        if {n for row in self.lessons for n in row.covers} != set(expected):
            raise ValueError(f"本批合计须覆盖且仅覆盖需求 {expected}")


def row_card(seq, row):
    # Environment references belong to the lesson that uses them. Capability
    # cards describe the transferable skill and do not carry runtime links.
    return Capability(
        id=f"cap.{seq}",
        requires=[f"cap.{n}" for n in row.requires],
        **row.model_dump(exclude={"requires", "title", "goal", "environments", "embedded_tools"}),
    )


def stage_sizes(total: int) -> list[int]:
    if not 1 <= total <= 120:
        raise ValueError("课数须在 1 到 120 之间")
    count = min(12, (total + 5) // 6)
    size, extra = divmod(total, count)
    return [size + int(i < extra) for i in range(count)]


async def plan_stages(run, provider, contract, domain, candidates, update, *, research=None):
    sizes = stage_sizes(contract.lessons)
    run.planning_budget(len(sizes), contract.lessons)
    context = {"research": research} if research and research.get("sources") else {}
    requirements = dict(enumerate(contract.must_have, 1))
    requirement_rows = [
        {"number": number, "description": description}
        for number, description in requirements.items()
    ]
    stage_slots = [
        {
            "index": index,
            "lesson_count": size,
            "required_output": (
                "一个可交付、可复核的阶段作品，必须承接前一阶段的产物并为下一阶段提供可用输入。"
            ),
        }
        for index, size in enumerate(sizes, 1)
    ]

    def validate_roadmap(value: Roadmap):
        value.check(sizes, set(requirements))

    update(f"分配 {len(sizes)} 个阶段的交付和验收要求")
    roadmap = await run.call(provider, "roadmap", dict(
        contract=contract, domain=domain, requirements=requirements,
        requirement_rows=requirement_rows, sizes=sizes, **context,
        stage_slots=stage_slots,
        plugin_rule="仅按真实实践需求声明 web_lab、python_runtime、node_runtime、data_workspace。"
                    "web_lab 模板为 web_request、web_access_control、web_forms。"
                    "环境使用 environment-orchestrator 和 project-scaffolder，无模型指定命令或 URL。",
        candidates=[{"name": c.name, "prerequisites": c.prerequisites} for c in candidates],
        roadmap_rule=(
            f"必须严格返回 {len(sizes)} 个 stages，顺序对应 stage_slots，不能少、不能多、不能合并。"
            f"每个阶段的 lesson_count 仅供规划参考，依次为 {sizes}。"
            "每个阶段必须有不同的 deliverable、variant 和至少两条具体 evidence。"
            "covers 必须是需求编号的非空子集，所有阶段合计恰好覆盖全部需求编号，"
            "final_checks 必须按需求编号完整返回。禁止用“阶段N”“提交产物”等泛化占位词代替真实交付物。"
            "返回对象只能包含 project、stages、final_checks 三个字段，不能在根部返回 lessons。"
        ),
    ), Roadmap, validate_roadmap,
        max_repair_attempts=2,
        repair_rule=(
            f"严格返回 {len(sizes)} 个 stages，不能添加或删除阶段，阶段课数槽位依次为 {sizes}。"
            "重新核对每个阶段的 covers，允许跨阶段复用，所有阶段的并集必须覆盖全部需求，"
            "final_checks 必须恰好等于全部需求编号。每个阶段都要写真实阶段作品、迁移场景和两条可观察验收证据。"
            "返回对象只能含 project、stages、final_checks，阶段只写 deliverable、evidence、variant、covers，不展开课时。"
        ),
        stop_on_duplicate_failure=True,
    )
    cards, stages, previous = [], [], []
    for index, (brief, size) in enumerate(zip(roadmap.stages, sizes, strict=True), 1):
        update(f"规划阶段 {index}/{len(sizes)} · {size} 课")
        start = len(cards) + 1
        allowed_references = {
            "interfaces": [item.id for item in roadmap.project.interfaces],
            "formats": [item.id for item in roadmap.project.formats],
            "environments": [item.id for item in roadmap.project.environments],
        }
        lessons = []
        prior = list(range(start - sizes[index - 2], start)) if index > 1 else []

        async def propose(first, count, covers, *, split=True):
            from .course_runtime import ProposalRejected
            last = first + count - 1
            rule = (
                f"只生成第 {first} 至 {last} 课，lessons 为恰好 {count} 个对象。"
                f"阶段范围 {start} 到 {start+size-1}，仅第 {start+size-1} 课做阶段独立验收。"
                f"本批 covers 的并集必须等于 {covers}，编号是需求号，非课号。"
                "requires 是全局课号，按实际依赖建立联系，不能依赖同课或后续内容。"
                "每课用一个新操作或判断推进阶段交付，注明可观察的证据，禁止重复教学。"
            )
            if prior and first == start:
                rule += f"首课必须基于上一阶段的产物，requires 至少引用 {prior} 中的一课。"
            data = dict(contract=contract, domain=domain, project=roadmap.project, brief=brief,
                        plugin_rule="课时 environments 必须引用已声明环境；" + plugins.planning_rule(),
                        start=first, size=count, previous=list(previous), requirements=requirements, **context,
                        stage_index=index, batch_covers=covers, batch_rule=rule,
                        previous_stage_numbers=prior if first == start else [],
                        prior_deliverable=stages[-1].deliverable if stages else None,
                        next_stages=[s.deliverable for s in roadmap.stages[index:]],
                        allowed_references=allowed_references,
                        used_titles=[item["title"] for item in previous],
                        title_rule=(
                            "title 必须是本课独有的具体教学标题，不能与 used_titles 中任何标题相同。"
                            "如果两个课时都涉及同一工具，必须按操作目标区分标题，例如“读取单个日志文件”"
                            "和“批量遍历日志目录”，不能重复使用工具名作为标题。"
                            "title 只描述学习者要完成的知识或操作，不得写插件名、运行器名、环境名、"
                            "plugin_id、mode 或“使用某某工具”。插件只能放在 embedded_tools 字段。"
                        ),
                        reference_rule=(
                            "引用字段是严格枚举。interfaces、formats、environments 只能从 "
                            "allowed_references 中逐字复制 ID。允许为空数组。"
                            "如果当前课时不需要某项，必须返回空数组。禁止把文件类型、库名、命令、"
                            "自然语言名称或未声明资源写入这些字段。"
                        ))
            try:
                batch = await run.call(
                    provider, "stage_lessons", data, StageLessons, lambda value: value.check(data),
                    max_repair_attempts=1, repair_rule=rule, stop_on_duplicate_failure=True,
                )
            except ProposalRejected:
                if not split or count < 3:
                    raise
                half = count // 2
                cut = max(1, len(covers) * half // count)
                await propose(first, half, covers[:cut], split=False)
                await propose(first + half, count - half, covers[cut:] or covers, split=False)
                return
            for seq, row in enumerate(batch.lessons, first):
                card = row_card(seq, row)
                cards.append(card)
                lessons.append(Lesson(title=row.title, goal=row.goal, teaches=[card.id], environments=row.environments,
                                      embedded_tools=row.embedded_tools))
                previous.append(dict(number=seq, title=row.title, capability=row.name))

        await propose(start, size, brief.covers)
        stages.append(Milestone(id=f"stage.{index}", lessons=lessons, **brief.model_dump(exclude={"covers"})))
    return MilestonePlan(project=roadmap.project, capabilities=cards, milestones=stages,
                         final_checks=roadmap.final_checks)
