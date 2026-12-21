from app import course_facts, course_model_router, model_calling
from app.course_stages import Roadmap, StageLessons


def test_course_model_router_assigns_explainable_routes():
    assert course_model_router.route_for("plan") == "deep"
    assert course_model_router.route_for("activities") == "fast"
    assert course_model_router.route_for("custom", lesson_count=30) == "long_course"


def test_prepare_provider_keeps_route_metadata():
    prepared = model_calling.prepare_provider({"model": "fixture", "api_format": "openai_chat"}, "plan")
    assert prepared.provider["_course_route"] == "deep"
    assert prepared.provider["_generation_policy"]["route"] == "deep"


def test_roadmap_shape_drift_is_normalized_before_strict_validation():
    value = course_facts.coerce_roadmap_payload({
        "project": {
            "environments": ["Python runtime"],
            "plugins": ["environment-orchestrator"],
        },
        "stages": [{
            "deliverable": "可运行工具",
            "evidence": ["运行输出", "对照样本记录"],
            "variant": "陌生输入",
            "covers": "1, 2",
        }],
        "final_checks": [1, 2],
    })
    roadmap = Roadmap.model_validate(value)
    assert roadmap.project.environments[0].kind == "python_runtime"
    assert roadmap.project.plugins[0].plugin_id == "environment-orchestrator"
    assert roadmap.stages[0].evidence == ["运行输出", "对照样本记录"]
    assert roadmap.stages[0].covers == [1, 2]


def test_stage_lessons_reference_shape_drift_is_normalized():
    value = course_facts.coerce_stage_lessons_payload({
        "lessons": [{
            "title": "读取日志",
            "goal": "读取并统计日志",
            "name": "日志读取",
            "requires": "cap.1, 2",
            "evidence": "输出一致",
            "transfer": "更换文件",
            "covers": "1,2",
            "kind": "procedure",
            "verification": "exact_result",
            "interfaces": "log-reader",
            "environments": "python-runtime",
            "embedded_tools": {"plugin_id": "python-runner", "mode": "code_runner"},
        }],
    })
    batch = StageLessons.model_validate(value)
    assert batch.lessons[0].requires == [1, 2]
    assert batch.lessons[0].covers == [1, 2]
    assert batch.lessons[0].interfaces == ["log-reader"]
    assert batch.lessons[0].embedded_tools[0].id == course_facts.normalize_key("python-runner-code_runner")


def test_stage_lessons_duplicate_title_is_preserved_for_strict_rejection():
    value = course_facts.coerce_stage_lessons_payload(
        {
            "lessons": [
                {
                    "title": "Python代码运行器",
                    "goal": "读取日志",
                    "name": "read-log",
                    "requires": [],
                    "evidence": "输出日志",
                    "transfer": "更换文件",
                    "covers": [1],
                    "kind": "procedure",
                    "verification": "exact_result",
                }
            ]
        },
        used_titles=["Python代码运行器"],
        start=2,
    )
    assert value["lessons"][0]["title"] == "Python代码运行器"
    assert value["lessons"][0]["covers"] == [1]
    assert value["lessons"][0]["name"] == "read-log"


def test_activity_list_shape_is_mapped_to_typed_sections():
    value = course_facts.coerce_activities_payload([
        {"type": "choice", "question": "一", "options": ["甲", "乙"], "correct": 0},
        {"type": "result", "instruction": "运行", "fixture": "x", "outputs": ["1", "2"]},
        {"type": "choice", "question": "二", "options": ["甲", "乙"], "correct": 1},
    ])
    assert value["quick"]["question"] == "一"
    assert value["challenge"]["question"] == "二"
    assert value["apply"]["outputs"][0]["value"] == "1"
    assert value["apply"]["outputs"][1]["name"] == "result_2"
    assert value["assessment"] is None


def test_activity_choice_deduplicates_redundant_distractor_without_changing_answer():
    value = course_facts.coerce_activities_payload({
        "quick": {
            "question": "哪一个是输入文件？",
            "options": ["input.csv", "input.csv ", "output.csv"],
            "correct": 0,
        },
        "apply": {
            "instruction": "读取文件",
            "fixture": "input.csv",
            "outputs": [{"name": "结果", "meaning": "文件名", "value": "input.csv"}],
            "hint": "看文件名",
            "explanation": "输入文件是 input.csv",
        },
        "challenge": {
            "question": "哪一个是输出文件？",
            "options": ["output.csv", "output.csv", "input.csv"],
            "correct": 0,
        },
    })
    assert value["quick"]["options"] == ["input.csv", "output.csv"]
    assert value["quick"]["correct"] == 0
    assert value["challenge"]["options"] == ["output.csv", "input.csv"]
    assert value["challenge"]["correct"] == 0


def test_activity_choice_keeps_two_duplicate_options_for_strict_rejection():
    value = course_facts.coerce_activities_payload({
        "quick": {
            "question": "哪一个是输入文件？",
            "options": ["input.csv", " input.csv "],
            "correct": 0,
        },
        "apply": {
            "instruction": "读取文件",
            "fixture": "input.csv",
            "outputs": [{"name": "结果", "meaning": "文件名", "value": "input.csv"}],
            "hint": "看文件名",
            "explanation": "输入文件是 input.csv",
        },
        "challenge": {
            "question": "哪一个是输出文件？",
            "options": ["output.csv", "input.csv"],
            "correct": 0,
        },
    })
    assert value["quick"]["options"] == ["input.csv", " input.csv "]
