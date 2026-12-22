from types import SimpleNamespace

from app.lce_adapter import request_from_course_facts, shadow_design_for_facts


def _facts():
    contract = SimpleNamespace(
        deliverable="完成一个可运行工具",
        known=["会写少量 Python"],
        acceptance=["程序能运行", "能处理新输入"],
        lessons=2,
        minutes_per_lesson=40,
    )
    capabilities = [
        SimpleNamespace(
            id="create",
            name="创建程序",
            requires=[],
            evidence="运行并看到输出",
            transfer="修改输出文本",
            covers=[1],
        ),
        SimpleNamespace(
            id="process",
            name="处理输入",
            requires=["create"],
            evidence="处理另一份输入",
            transfer="更换输入后仍能运行",
            covers=[2],
        ),
    ]
    lessons = [
        SimpleNamespace(teaches=["create"], environments=["python"]),
        SimpleNamespace(teaches=["process"], environments=["python"]),
    ]
    return SimpleNamespace(
        contract=contract,
        plan=SimpleNamespace(
            capabilities=capabilities,
            final_checks=[1, 2],
            milestones=[SimpleNamespace(lessons=lessons)],
            project=SimpleNamespace(
                environments=[
                    SimpleNamespace(
                        id="python",
                        purpose="运行课程代码",
                        entry_path="workspace/main.py",
                    )
                ]
            ),
        ),
    )


def test_request_mapping_uses_real_environment_lesson_and_final_checks():
    payload = request_from_course_facts(_facts())

    assert payload["assessment"]["targets"] == ["create", "process"]
    assert [step["capability"] for step in payload["assessment"]["steps"]] == ["create", "process"]
    assert payload["assessment"]["steps"][1]["prerequisites"] == ["create"]
    assert [s["covers"] for s in payload["assessment"]["steps"]] == [["requirement.1"], ["requirement.2"]]
    assert payload["capabilities"][0]["environment"] == "python"
    assert payload["environments"][0]["at"] == "create"
    assert payload["environments"][0]["directory"] == "workspace/main.py"


def test_shadow_design_loads_sibling_engine_and_validates_once():
    result = shadow_design_for_facts(_facts())

    assert result["version"] == "lce.3"
    assert result["shadow_source"] == "course-compiler.4"
    assert result["validation"]["passed"] is True
