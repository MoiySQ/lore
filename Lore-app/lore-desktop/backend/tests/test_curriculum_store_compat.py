from __future__ import annotations

from pathlib import Path


def test_get_curriculum_reads_legacy_yaml_when_facts_are_missing(tmp_path: Path, monkeypatch):
    from app import curriculum_store

    monkeypatch.setattr(curriculum_store, "workspace_dir", lambda: tmp_path)
    subject = tmp_path / ".learning" / "subjects" / "legacy-course"
    subject.mkdir(parents=True)
    (subject / "curriculum.yaml").write_text(
        """
nodes:
  - id: first.lesson
    title: 第一课
    kind: 概念
    objective: 能完成第一课
    prerequisites: []
edges: []
""".lstrip(),
        encoding="utf-8",
    )

    curriculum = curriculum_store.get_curriculum("legacy-course")

    assert curriculum is not None
    assert curriculum["nodes"][0]["id"] == "first.lesson"
    assert curriculum["nodes"][0]["title"] == "第一课"


def test_get_curriculum_prefers_validated_facts_over_legacy_yaml(tmp_path: Path, monkeypatch):
    from app import course_facts, curriculum_store

    monkeypatch.setattr(curriculum_store, "workspace_dir", lambda: tmp_path)
    subject = tmp_path / ".learning" / "subjects" / "facts-course"
    subject.mkdir(parents=True)
    (subject / "curriculum.yaml").write_text(
        "nodes: []\nedges: []\n",
        encoding="utf-8",
    )

    contract = course_facts.LearningContract(
        subject="事实课程",
        level="零基础",
        environment="隔离测试环境",
        deliverable="完成课程目标",
        must_have=["完成课程目标"],
        acceptance=["提交结果", "说明过程"],
        lessons=1,
    )
    plan = {
        "project": {"files": [], "interfaces": [], "formats": []},
        "capabilities": [{
            "id": "orientation",
            "name": "课程导览",
            "requires": [],
            "evidence": "能说明课程路径",
            "transfer": "能将路径用于后续学习",
            "covers": [1],
            "kind": "concept",
            "verification": "rubric",
        }],
        "milestones": [{
            "id": "stage.orientation",
            "deliverable": "完成课程目标",
            "evidence": ["提交结果", "说明过程"],
            "variant": "更换材料后复述",
            "lessons": [{
                "title": "事实导览",
                "teaches": ["orientation"],
                "goal": "理解课程路径",
            }],
        }],
        "final_checks": [1],
    }
    course_facts.save(subject, course_facts.CourseFacts(contract=contract, plan=plan))

    curriculum = curriculum_store.get_curriculum("facts-course")

    assert curriculum is not None
    assert curriculum["nodes"][0]["id"] == "orientation"
    assert curriculum["nodes"][0]["title"] == "事实导览"
