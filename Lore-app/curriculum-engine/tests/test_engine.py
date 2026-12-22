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


@pytest.mark.parametrize("at", ["b", "missing"])
def test_design_cannot_promise_a_term_that_is_defined_too_late(at):
    plan = design(request(node("a", terminology=["t"]), node("b", ["a"]),
                          terms=[dict(id="t", title="终端", at=at, meaning="命令窗口",
                                      purpose="运行", example="输入命令", misconception="用来编辑文件")]))
    assert not plan.feasible
    assert not simulate(plan).passed and "term" in codes(plan)


def test_definition_and_use_are_distinct_teaching_events():
    plan = design(request(node("a"), node("b", ["a"], terminology=["t"]),
                          terms=[dict(id="t", title="终端", at="a", meaning="命令窗口",
                                      purpose="运行", example="输入命令", misconception="用来编辑文件")]))
    assert [(s.term_defined, s.terms) for s in plan.states] == [(["t"], []), ([], ["t"])]


def test_an_assessment_cannot_supply_its_own_missing_resources():
    raw = request(node("use", needs=["computer"], covers=["r"]))
    raw["assessment"].update(requirements=[dict(id="r", action="运行", evidence="输出", resources=["computer"])],
                             steps=[dict(id="s", action="运行", evidence="输出", resources=["computer"],
                                         capability="use", covers=["r"])])
    assert {"reverse_resource", "reverse_step_resource"} <= codes(design(raw))
    raw["learner"] = {"resources": ["computer"]}
    assert not codes(design(raw))


def test_backchain_prunes_unneeded_and_preserves_shared_conditions_and_known():
    plan = design(request(node("noise"), node("base"), node("manual", ["base"]),
                          node("read", ["base"]), node("report", ["read", "base"], alternatives=[["missing"], ["manual"]])))
    assert [n.id for n in plan.lessons] == ["base", "manual", "read", "report"]
    assert set(plan.graph["report"]) == {"manual", "read"}
    assert "base" in explain(plan, "report")["requires"]
    assert not codes(CurriculumPlan.model_validate_json(plan.model_dump_json()))
    assert plan.states[-1].independent == []
    assert all(not state.verified for state in plan.states)
    assert plan.states[-1].planned_practice == ["report"]
    assert not plan.learner.skills


def test_reverse_binding_is_by_evidence_key_never_position():
    from lore_curriculum.binding import bind_assessment
    spec = dict(task="提交报告", evidence="一致", failure="漏行", checks=[
        dict(key=k, action=k, evidence="核对" + k, final=k == "deliver")
        for k in ("create", "run", "deliver")])
    rows = [dict(n=1, assesses=["create", "run"]), dict(n=2, assesses=[]),
            dict(n=3, assesses=["deliver"])]
    bound = bind_assessment(spec, rows)
    assert [s["capability"] for s in bound["assessment_steps"]] == ["cap.1", "cap.1", "cap.3"]
    assert bound["final_capabilities"] == ["cap.3"]
    assert bound["lessons"][1]["covers"] == []
    for invalid in (["missing"], ["create"]):
        with pytest.raises(ValueError):
            bind_assessment(spec, [rows[0], dict(n=2, assesses=invalid), rows[2]])
    with pytest.raises(ValueError):
        bind_assessment(spec, rows[:2])
    with pytest.raises(ValueError):
        bind_assessment(dict(spec, checks=spec["checks"][:2]), rows[:2])


def test_final_assessment_must_be_last_lesson():
    from lore_curriculum.binding import bind_assessment
    spec = dict(task="提交报告", evidence="一致", failure="漏行", checks=[
        dict(key="run", action="运行", evidence="输出", final=False),
        dict(key="deliver", action="交付", evidence="报告", final=True),
    ])
    with pytest.raises(ValueError, match="最后一课"):
        bind_assessment(spec, [
            dict(n=1, assesses=["deliver"]),
            dict(n=2, assesses=["run"]),
        ])
    bound = bind_assessment(spec, [
        dict(n=1, assesses=["run"]),
        dict(n=2, assesses=["deliver"]),
    ])
    assert bound["final_capabilities"] == ["cap.2"]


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


def test_valid_teaching_sequence_is_preserved_without_fake_edges():
    raw = request(node("a"), node("b", ["a"]), node("c", ["a"]), node("d", ["c", "b"]),
                  sequence=["a", "b", "c", "d"])
    plan = design(raw)
    assert [lesson.id for lesson in plan.lessons] == raw["sequence"]
    assert plan.graph["c"] == ["a"]
    assert not evaluate(design(dict(raw, sequence=["b", "a", "c", "d"]))).passed


def test_simulation_does_not_credit_missing_artifacts_or_skills():
    plan = design(request(node("a", uses=["absent"], creates=["out"]),
                          node("b", ["a"], uses=["out"])))
    report = simulate(plan)
    assert {f.node for f in report.findings if f.code == "simulation_artifact"} == {"a", "b"}
    assert not any(s.explained or s.artifacts for s in report.states)
    assert not repair(plan, report.findings).feasible


def test_resource_and_artifact_sources_constrain_closure():
    plan = design(request(node("make", creates=["input"]), node("use", uses=["input"], needs=["computer"])))
    assert plan.graph["use"] == ["make"]
    assert not simulate(plan, {"unavailable": ["computer"], "skills": {"use": "assisted", "make": "assisted"}}).passed
    assert not evaluate(design(request(node("long", minutes=70), session_minutes=30))).passed


def test_reverse_contract_rejects_uncovered_assessment_requirement():
    raw = request(node("finish"))
    raw["assessment"]["requirements"] = ["可运行", "可解释"]
    raw["capabilities"][0]["covers"] = ["可运行"]
    plan = design(raw)
    assert "reverse_coverage" in codes(plan)
    assert not evaluate(plan).passed


def test_reverse_contract_rejects_unknown_requirement_reference():
    raw = request(node("finish"))
    raw["assessment"]["requirements"] = ["可运行"]
    raw["capabilities"][0]["covers"] = ["不存在"]
    plan = design(raw)
    assert "reverse_contract" in codes(plan)
    assert not evaluate(plan).passed


def test_reverse_contract_covers_target_without_breaking_candidate_pruning():
    raw = request(node("noise"), node("finish"))
    raw["assessment"]["requirements"] = ["可运行"]
    raw["capabilities"][1]["covers"] = ["可运行"]
    plan = design(raw)
    assert evaluate(plan).passed
    assert [lesson.id for lesson in plan.lessons] == ["finish"]


def test_reverse_audit_uses_ordered_step_coverage():
    raw = request(node("finish"))
    raw["assessment"]["requirements"] = [{
        "id": "deliver_report",
        "action": "生成报告",
        "evidence": "报告存在",
    }]
    raw["assessment"]["steps"] = [{
        "id": "step.1",
        "action": "生成报告",
        "evidence": "报告存在",
        "capability": "finish",
        "covers": ["deliver_report"],
    }]
    # The capability is intentionally left without covers. The ordered
    # assessment trace is the source of truth for executable evidence.
    plan = design(raw)
    assert "reverse_step_coverage" not in codes(plan)
    assert evaluate(plan).passed


def test_structured_assessment_requirement_checks_terms_and_resources():
    raw = request(node("finish", terminology=["terminal"]))
    raw["assessment"]["requirements"] = [{
        "id": "run_program",
        "action": "在终端运行程序",
        "evidence": "看到程序输出",
        "terms": ["terminal"],
        "resources": ["computer"],
    }]
    raw["capabilities"][0]["covers"] = ["run_program"]
    plan = design(raw)
    assert "reverse_term" in codes(plan)
    assert "reverse_resource" in codes(plan)
    assert not evaluate(plan).passed


def test_string_assessment_requirements_remain_backward_compatible():
    raw = request(node("finish"))
    raw["assessment"]["requirements"] = ["可运行"]
    raw["capabilities"][0]["covers"] = ["可运行"]
    plan = design(raw)
    assert plan.request.assessment.requirements[0].id == "requirement.1"
    assert evaluate(plan).passed


def test_ordered_assessment_steps_are_checked_independently():
    raw = request(node("start"), node("finish", ["start"]))
    raw["assessment"]["steps"] = [
        {
            "id": "step.1",
            "action": "先运行程序",
            "evidence": "看到输出",
            "capability": "finish",
            "prerequisites": [],
            "terms": ["terminal"],
            "resources": ["computer"],
        }
    ]
    plan = design(raw)
    found = codes(plan)
    assert {"reverse_step_order", "reverse_step_term", "reverse_step_resource"} <= found
    assert not evaluate(plan).passed


def test_ordered_assessment_steps_accept_a_complete_trace():
    raw = request(node("start"), node("finish", ["start"]))
    raw["learner"] = {"resources": ["computer"]}
    raw["terms"] = [dict(
        id="terminal", title="终端", requires=[], at="start",
        meaning="输入文字命令的窗口", purpose="运行程序",
        example="输入 python main.py", misconception="不是代码编辑器",
    )]
    raw["assessment"]["steps"] = [
        {
            "id": "step.1",
            "action": "先准备运行材料",
            "evidence": "材料存在",
            "capability": "start",
            "terms": ["terminal"],
            "resources": ["computer"],
        },
        {
            "id": "step.2",
            "action": "再运行程序",
            "evidence": "看到输出",
            "capability": "finish",
            "prerequisites": ["start"],
        },
    ]
    raw["capabilities"][0]["terminology"] = ["terminal"]
    plan = design(raw)
    assert not {f.code for f in plan.issues if f.code.startswith("reverse_step")}


def test_reject_step_that_claims_another_lessons_outcome_even_after_reload():
    raw = request(node("count"), node("report", ["count"]))
    raw["assessment"].update(
        requirements=[dict(id="write", action="写报告", evidence="报告存在")],
        steps=[dict(id="save", action="写报告", evidence="报告存在", capability="count", covers=["write"])],
    )
    raw["capabilities"][1]["covers"] = ["write"]
    plan = design(raw)
    assert "reverse_step_coverage" in codes(plan)
    plan.issues.clear()
    assert not validate(plan.model_dump()).passed


def test_final_capabilities_are_one_unambiguous_source_of_goals():
    raw = request(node("extra"), node("start"), node("finish", ["start"]))
    raw["assessment"]["final_capabilities"] = raw["assessment"].pop("targets")
    assert [l.id for l in design(raw).lessons] == ["start", "finish"]
    raw["assessment"]["targets"] = ["extra", "finish"]
    with pytest.raises(ValueError):
        design(raw)
