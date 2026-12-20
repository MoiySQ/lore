from __future__ import annotations

from app.course_gates import quality_problems, quality_report


def test_quality_gate_rejects_duplicate_nodes_and_dangling_prerequisites():
    data = {
        "nodes": [
            {"id": "lesson.001", "title": "第一课", "objective": "完成目标",
             "prerequisites": [], "practice": "随堂自测：完成练习"},
            {"id": "lesson.001", "title": "重复课", "objective": "完成目标",
             "prerequisites": ["lesson.404"], "practice": "结课实操：交付作品"},
        ],
        "edges": [],
    }

    messages = "\n".join(item["message"] for item in quality_problems(data))

    assert "节点 ID 重复" in messages
    assert "前置课时不存在" in messages


def test_quality_gate_requires_final_checkpoint():
    data = {
        "nodes": [
            {"id": "lesson.001", "title": "第一课", "objective": "完成目标",
             "prerequisites": [], "practice": "随堂自测：完成练习"},
            {"id": "lesson.002", "title": "第二课", "objective": "完成目标",
             "prerequisites": ["lesson.001"], "practice": "随堂自测：继续练习"},
        ],
        "edges": [{"from": "lesson.001", "to": "lesson.002"}],
    }

    assert any(
        "最后一课必须包含结课验收" in item["message"]
        for item in quality_problems(data)
    )


def test_quality_report_tracks_goal_progression_facts_and_content_quality():
    data = {
        "contract": {"must_have": ["能完成 A", "能完成 B"]},
        "facts": {
            "nodes": {
                "lesson.001": {"title": "事实标题", "objective": "事实目标"},
            }
        },
        "nodes": [
            {
                "id": "lesson.001",
                "title": "已改标题",
                "objective": "已改目标",
                "difficulty": 3,
                "teaches": ["cap.a"],
                "covers": [1],
                "requires": [],
                "prerequisites": [],
                "practice": "随堂自测：完成练习",
                "example": {"language": "python", "code": ""},
                "exercises": [{"prompt": "", "answer": "A"}],
            },
            {
                "id": "lesson.002",
                "title": "第二课",
                "objective": "完成 B",
                "difficulty": 2,
                "teaches": ["cap.b"],
                "covers": [],
                "requires": ["cap.missing"],
                "prerequisites": ["lesson.001"],
                "practice": "结课实操：交付作品",
            },
        ],
        "edges": [{"from": "lesson.001", "to": "lesson.002"}],
    }

    report = quality_report(data)
    assert report["version"]
    assert {"structure", "goal_coverage", "difficulty", "facts",
            "examples", "exercises", "coherence"} <= {
                check["id"] for check in report["checks"]
            }
    messages = "\n".join(item["message"] for item in report["problems"])
    assert "学习目标未被课程覆盖" in messages
    assert "难度递进不合法" in messages
    assert "课时事实不一致" in messages
    assert "示例不可执行" in messages
    assert "练习无效" in messages
    assert "跨课时能力依赖未满足" in messages
    assert report["summary"]["failed"] >= 6


def test_quality_report_marks_optional_checks_when_projection_has_no_content_fields():
    data = {
        "nodes": [
            {"id": "lesson.001", "title": "第一课", "objective": "完成目标",
             "prerequisites": [], "practice": "结课实操：完成作品"},
        ],
        "edges": [],
    }

    report = quality_report(data)
    checks = {check["id"]: check for check in report["checks"]}
    assert checks["examples"]["status"] == "skipped"
    assert checks["exercises"]["status"] == "skipped"
    assert report["summary"]["failed"] == 0
