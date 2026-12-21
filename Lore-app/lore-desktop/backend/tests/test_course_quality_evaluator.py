from app.course_gates import evaluate_course_quality


def _course():
    return {
        "contract": {"must_have": ["能完成项目", "能验收结果"]},
        "nodes": [
            {
                "id": "lesson.1", "title": "读取输入", "objective": "读取输入并解释结果",
                "kind": "实操", "covers": [1], "requires": [], "teaches": ["cap.1"],
                "stage_index": 1, "practice": "提交可复核的读取结果",
                "checkpoint": None,
            },
            {
                "id": "lesson.2", "title": "完成验收", "objective": "完成项目并核对结果",
                "kind": "实验", "covers": [2], "requires": ["cap.1"], "teaches": ["cap.2"],
                "stage_index": 2, "practice": "提交最终交付物",
                "checkpoint": {"task": "验收"},
            },
        ],
        "edges": [{"from": "lesson.1", "to": "lesson.2"}],
    }


def test_quality_evaluator_is_reproducible_and_reports_dimensions():
    first = evaluate_course_quality(_course(), sample_size=1, seed="fixed")
    second = evaluate_course_quality(_course(), sample_size=1, seed="fixed")
    assert first == second
    assert first["version"] == "course-quality.3"
    assert first["sample_size"] == 1
    assert {item["id"] for item in first["dimensions"]} >= {
        "structure", "goal_coverage", "engineering", "content", "exercises",
    }


def test_quality_evaluator_keeps_hard_gate_failures_visible():
    course = _course()
    course["nodes"][1]["requires"] = ["cap.missing"]
    report = evaluate_course_quality(course, seed="fixed")
    assert report["status"] == "review"
    assert report["hard_problems"]
