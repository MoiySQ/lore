from __future__ import annotations

import copy

import pytest

from app import lce_adapter


def _request() -> dict:
    def node(key: str, requires: list[str], milestone: str) -> dict:
        return dict(
            id=key,
            title=f"学会{key}",
            requires=requires,
            demo=f"演示{key}操作",
            practice=f"独立完成{key}并核对结果",
            evidence=f"检查{key}结果",
            recover=f"检查{key}的输入",
            milestone=milestone,
            covers=[f"requirement.{key}"],
        )

    return dict(
        goal="独立生成文本报告",
        lessons=3,
        session_minutes=40,
        assessment=dict(
            task="新文件生成报告",
            evidence="统计与人工核对一致",
            failure="漏计空行",
            targets=["c"],
            requirements=[
                dict(id=f"requirement.{name}", action=f"完成需求 {name}", evidence=f"证据 {name}")
                for name in ("a", "b", "c")
            ],
        ),
        capabilities=[
            node("a", [], "准备"),
            node("b", ["a"], "处理"),
            node("c", ["b"], "交付"),
        ],
    )


def _plan() -> dict:
    return lce_adapter.design_curriculum(_request())


def test_engine_plan_projects_to_valid_lore_facts():
    facts = lce_adapter.facts_from_plan(_plan(), subject="文本报告入门", level="零基础")

    outlines = facts.outlines()
    assert [row["id"] for row in outlines] == ["a", "b", "c"]
    assert [row["prerequisites"] for row in outlines] == [[], ["a"], ["b"]]
    assert outlines[-1]["checkpoint"] is not None
    assert outlines[-1]["checkpoint"]["task"]
    curriculum = facts.curriculum(enriched=True)
    assert [node["title"] for node in curriculum["nodes"]] == ["学会a", "学会b", "学会c"]
    assert {edge["reason"] for edge in curriculum["edges"]} == {"前置能力"}
    assert len(facts.plan.milestones) == 3
    assert facts.contract.lessons == 3
    assert facts.contract.must_have == ["完成需求 a", "完成需求 b", "完成需求 c"]
    # 反推引擎的逐课设计随课程事实保存，逐课生成链路按它示范、实操与纠错。
    assert facts.plan.capabilities[0].demo == "演示a操作"
    assert facts.plan.capabilities[0].practice == "独立完成a并核对结果"
    assert facts.plan.capabilities[0].recover == "检查a的输入"
    assert outlines[0]["design"]["demo"] == "演示a操作"
    assert outlines[0]["design"]["practice"] == "独立完成a并核对结果"
    assert outlines[0]["design"]["evidence"] == "检查a结果"
    assert outlines[0]["design"]["recover"] == "检查a的输入"
    scope = facts.scope(1, outlines=outlines)
    assert scope["lesson"]["design"]["demo"] == "演示a操作"
    assert scope["lesson"]["design"]["practice"] == "独立完成a并核对结果"


def test_engine_plan_bridge_refuses_plan_that_fails_engine_evaluation():
    broken = copy.deepcopy(_plan())
    broken["lessons"][0]["teaches"] = []
    broken["request"]["capabilities"][0]["requires"] = ["missing"]

    with pytest.raises(ValueError):
        lce_adapter.facts_from_plan(broken, subject="文本报告入门")


def test_bridge_is_deterministic():
    plan = _plan()
    first = lce_adapter.facts_from_plan(plan, subject="文本报告入门").model_dump(mode="json")
    second = lce_adapter.facts_from_plan(plan, subject="文本报告入门").model_dump(mode="json")

    assert first == second
