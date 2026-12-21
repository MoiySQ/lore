from __future__ import annotations

import random

import pytest

from lore_curriculum import design, evaluate, explain, repair, simulate, validate
from lore_curriculum.graph import reduce_edges
from lore_curriculum.schemas import CurriculumPlan


def node(key, requires=(), **kw):
    return dict(id=key, title=f"学习{key}", requires=list(requires), demo=f"演示{key}操作",
                practice=f"换一个例子做{key}", evidence=f"检查{key}结果", recover=f"检查{key}的输入", **kw)


def request(*nodes, **kw):
    return dict(goal="独立生成报告", assessment=dict(task="新文件生成报告", evidence="统计与人工核对一致",
                failure="漏计空行", targets=[nodes[-1]["id"]]), capabilities=nodes, **kw)


def codes(plan):
    return {x.code for x in validate(plan).findings}


def test_backchain_prunes_unneeded_and_preserves_shared_conditions_and_known():
    plan = design(request(node("noise"), node("base"), node("manual", ["base"]),
                          node("read", ["base"]), node("report", ["read", "base"], alternatives=[["missing"], ["manual"]])))
    assert [n.id for n in plan.lessons] == ["base", "manual", "read", "report"]
    assert set(plan.graph["report"]) == {"manual", "read"}
    assert "base" in explain(plan, "report")["requires"]
    assert not codes(CurriculumPlan.model_validate_json(plan.model_dump_json()))
    assert plan.states[-1].independent == ["base", "manual", "read", "report"]
    assert not plan.learner.skills


def test_unknown_and_self_report_are_not_mastery():
    plan = design(request(node("python"), node("shell"), node("run", ["python", "shell"]),
                          learner={"skills": {"python": "independent", "shell": "reported"}}))
    assert [n.id for n in plan.lessons] == ["shell", "run"]
    assert plan.lessons[0].diagnostic
    assert not codes(plan)
    assert simulate(plan, {"skills": {}}).findings


@pytest.mark.parametrize("nodes,issue", [
    ([node("a", ["b"]), node("b", ["a"])], "cycle"),
    ([node("a", ["missing"])], "missing"),
    ([node("run", uses=["webtool"])], "artifact"),
    ([node("run", environment="python")], "environment"),
    ([node("run", terminology=["terminal"])], "term"),
])
def test_hard_defects_cannot_be_averaged_out(nodes, issue):
    plan = design(request(*nodes))
    assert issue in codes(plan)
    assert not evaluate(plan).passed


def test_delayed_setup_and_steps_cannot_be_justified_by_later_teaching():
    plan = design(request(node("use", environment="lab"), node("setup", ["use"]),
                          environments=[dict(id="lab", owner="学生", purpose="操作", setup="打开", at="setup",
                                             directory="桌面", run="运行", verify="检查", cleanup="关闭", recover="重开")]))
    assert "environment" in codes(plan)


def test_repair_is_bounded_and_does_not_mutate_input():
    plan = design(request(node("start", creates=["data"]), node("read", ["start"], uses=["data"])))
    plan.lessons.reverse()
    assert {"artifact", "prerequisite"} <= codes(plan)
    fixed = repair(plan, validate(plan).findings)
    assert not codes(fixed)
    assert plan.lessons[0].id == "read"
    assert repair(repair(fixed, []), []).rounds <= 2


def test_capacity_conflict_preserves_necessary_nodes():
    plan = design(request(*(node(str(i), [str(i-1)] if i else []) for i in range(4)), lessons=3))
    assert "capacity" in codes(plan)
    assert plan.minimum_lessons == 4 and len(plan.lessons) == 4
    assert not plan.feasible


def test_boundary_and_graph_reachability():
    plan = design(request(*(node(str(i), [str(i-1)] if i else []) for i in range(120))))
    assert not codes(plan) and len(plan.lessons) == 120
    rng = random.Random(11)
    for size in range(2, 45):
        graph = {i: [j for j in range(i) if rng.random() < .35] for i in range(size)}
        small = reduce_edges(graph)
        def closure(g):
            result = {}
            for i, deps in g.items():
                result[i] = set(deps).union(*(result[d] for d in deps))
            return result
        assert closure(graph) == closure(small)
        for i, deps in small.items():
            for d in deps:
                assert d not in set().union(*(closure(small)[p] for p in deps if p != d))


def test_same_lesson_reworded_title_and_no_increment():
    a, b = node("a"), node("b", ["a"])
    b.update({k: a[k] for k in ("demo", "practice", "evidence")})
    assert "duplicate" in codes(design(request(a, b)))


def test_valid_lesson_can_start_from_zero_and_same_step_setup():
    plan = design(request(node("make", creates=["data"], environment="lab"),
                          node("read", ["make"], uses=["data"]), environments=[
                              dict(id="lab", owner="学生", purpose="操作", setup="打开", at="make",
                                   directory="桌面", run="运行", verify="检查", cleanup="关闭", recover="重开")]))
    assert simulate(plan).passed and evaluate(plan).passed and evaluate(plan).score >= .85
    assert plan.states[0].artifacts[0].source == "make"


def test_environment_ready_in_previous_lesson_does_not_index_current_lesson():
    plan = design(request(
        node("make", creates=["data"], environment="lab"),
        node("read", ["make"], uses=["data"], environment="lab"),
        environments=[dict(id="lab", owner="学生", purpose="操作", setup="打开", at="make",
                           directory="桌面", run="运行", verify="检查", cleanup="关闭", recover="重开")],
    ))
    assert "environment" not in codes(plan)
    assert evaluate(plan).passed


def test_small_capabilities_share_time_but_minutes_are_bounded():
    a, b = node("a", minutes=10), node("b", ["a"], minutes=15)
    assert len(design(request(a, b, lessons=1)).lessons) == 2
    assert "capacity" in codes(design(request(a, b, minutes=20)))


def test_no_credit_for_broken_steps_or_omitted_targets():
    plan = design(request(node("a", uses=["absent"]), node("b", ["a"])))
    assert not plan.states[-1].independent
    plan.lessons.pop()
    assert "goal" in codes(plan)


def test_blocked_alternative_is_skipped():
    plan = design(request(node("online", needs=["net"]), node("book"),
                          node("finish", alternatives=[["online"], ["book"]]), learner={"unavailable": ["net"]}))
    assert plan.graph["finish"] == ["book"]
