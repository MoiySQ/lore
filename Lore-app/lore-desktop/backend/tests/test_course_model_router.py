from app import course_facts, course_model_router, model_calling


def test_course_model_router_assigns_explainable_routes():
    assert course_model_router.route_for("plan") == "deep"
    assert course_model_router.route_for("activities") == "fast"
    assert course_model_router.route_for("custom", lesson_count=30) == "long_course"


def test_prepare_provider_keeps_route_metadata():
    prepared = model_calling.prepare_provider({"model": "fixture", "api_format": "openai_chat"}, "plan")
    assert prepared.provider["_course_route"] == "deep"
    assert prepared.provider["_generation_policy"]["route"] == "deep"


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
