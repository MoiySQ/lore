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
    # 反推引擎的逐课设计保存在 CourseFacts.designs，不扩展 Capability 形状。
    assert facts.designs["a"]["demo"] == "演示a操作"
    assert facts.designs["a"]["practice"] == "独立完成a并核对结果"
    assert facts.designs["a"]["recover"] == "检查a的输入"
    # 设计只随生成提示传递，不进入 outline/scope，避免旧课的 source_hash 失效。
    assert "design" not in outlines[0]
    assert "design" not in facts.scope(1, outlines=outlines)["lesson"]
    design = facts.lesson_design(1, outlines=outlines)
    assert design["demo"] == "演示a操作"
    assert design["practice"] == "独立完成a并核对结果"
    assert design["evidence"] == "检查a结果"
    assert design["recover"] == "检查a的输入"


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


def test_engine_plan_projects_terms_and_environments():
    request = _request()
    request["terms"] = [dict(
        id="term.report", title="汇总", aliases=["合计"], at="a",
        meaning="把多行输入按规则合并后的结果", purpose="用统一口径核对结果", example="合计三行数字",
        misconception="把汇总当成简单罗列",
    )]
    request["capabilities"][0]["terminology"] = ["term.report"]
    request["environments"] = [dict(
        id="env.shell", name="本地终端", kind="python_runtime", at="a", purpose="运行报告脚本",
        owner="学习者本地", directory="课程工作区", setup="打开终端并确认 Python 可用",
        run="运行本课脚本", verify="输出与说明一致", cleanup="关闭终端", recover="重新打开终端",
    )]
    request["capabilities"][0]["environment"] = "env.shell"
    plan = lce_adapter.design_curriculum(request)
    facts = lce_adapter.facts_from_plan(plan, subject="文本报告入门", level="零基础")

    assert facts.terms[0].key == "report"
    assert facts.terms[0].term == "汇总"
    assert facts.terms[0].lesson == "a"
    assert facts.terms[0].aliases == ["合计"]
    environment = facts.plan.project.environments[0]
    assert environment.id == "env.shell"
    assert environment.name == "本地终端"
    assert environment.kind == "python_runtime"
    assert environment.setup == ["打开终端并确认 Python 可用"]
    assert environment.network == "local"
    outlines = facts.outlines()
    assert outlines[0]["environments"] == ["env.shell"]
    from app import glossary
    entries = glossary.from_facts(facts)
    assert [entry.term for entry in entries] == ["汇总"]
    assert "合计" in entries[0].aliases
    assert "把汇总当成简单罗列" in entries[0].course_context
