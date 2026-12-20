"""Bounded planning for long courses. Each validated stage is independently reusable."""
from __future__ import annotations

from pydantic import Field, StrictInt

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
        if (len(self.final_checks) != len(requirements) or set(self.final_checks) != requirements
                or {n for s in self.stages for n in s.covers} != requirements):
            raise ValueError(f"阶段与最终验收均须覆盖全部需求 {sorted(requirements)}")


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


class StageLessons(Fact):
    lessons: list[PlannedLesson] = Field(min_length=1, max_length=10)

    def check(self, data):
        start, size = data["start"], data["size"]
        if len(self.lessons) != size:
            raise ValueError(f"本阶段必须恰好 {size} 课，实际 {len(self.lessons)} 课")
        titles = {item["title"] for item in data["previous"]}
        project = data["project"]
        interfaces, formats = indexed(project.interfaces), indexed(project.formats)
        for seq, row in enumerate(self.lessons, start):
            if row.title in titles:
                raise ValueError(f"重复课名 {row.title}")
            titles.add(row.title)
            if any(not 1 <= n < seq for n in row.requires):
                raise ValueError(f"第 {seq} 课只能依赖序号更小的课")
            if len(set(row.requires)) != len(row.requires) or len(set(row.covers)) != len(row.covers):
                raise ValueError(f"第 {seq} 课存在重复依赖或需求编号")
            if set(row.interfaces) - interfaces.keys() or set(row.formats) - formats.keys():
                raise ValueError(f"第 {seq} 课引用了不存在的接口或格式")
            row_card(seq, row)
        if {n for row in self.lessons for n in row.covers} != set(data["brief"].covers):
            raise ValueError(f"本阶段合计须覆盖且仅覆盖需求 {data['brief'].covers}")


def row_card(seq, row):
    return Capability(id=f"cap.{seq}", requires=[f"cap.{n}" for n in row.requires],
                      **row.model_dump(exclude={"requires", "title", "goal"}))


def stage_sizes(total: int) -> list[int]:
    if not 1 <= total <= 120:
        raise ValueError("课数须在 1 到 120 之间")
    count = min(12, (total + 5) // 6)
    size, extra = divmod(total, count)
    return [size + int(i < extra) for i in range(count)]


async def plan_stages(run, provider, contract, domain, candidates, update, *, research=None):
    sizes = stage_sizes(contract.lessons)
    run.planning_budget(len(sizes))
    context = {"research": research} if research and research.get("sources") else {}
    requirements = dict(enumerate(contract.must_have, 1))
    update(f"分配 {len(sizes)} 个阶段的交付和验收要求")
    roadmap = await run.call(provider, "roadmap", dict(
        contract=contract, domain=domain, requirements=requirements, sizes=sizes, **context,
        candidates=[{"name": c.name, "prerequisites": c.prerequisites} for c in candidates],
    ), Roadmap, lambda value: value.check(sizes, set(requirements)))
    cards, stages, previous = [], [], []
    for index, (brief, size) in enumerate(zip(roadmap.stages, sizes, strict=True), 1):
        update(f"规划阶段 {index}/{len(sizes)} · {size} 课")
        start = len(cards) + 1
        data = dict(contract=contract, domain=domain, project=roadmap.project, brief=brief,
                    start=start, size=size, previous=list(previous), requirements=requirements, **context,
                    next_stages=[s.deliverable for s in roadmap.stages[index:]])
        batch = await run.call(provider, "stage_lessons", data, StageLessons, lambda value: value.check(data))
        lessons = []
        for seq, row in enumerate(batch.lessons, start):
            card = row_card(seq, row)
            cards.append(card)
            lessons.append(Lesson(title=row.title, goal=row.goal, teaches=[card.id]))
            previous.append(dict(number=seq, title=row.title, capability=row.name))
        stages.append(Milestone(id=f"stage.{index}", lessons=lessons, **brief.model_dump(exclude={"covers"})))
    return MilestonePlan(project=roadmap.project, capabilities=cards, milestones=stages,
                         final_checks=roadmap.final_checks)
