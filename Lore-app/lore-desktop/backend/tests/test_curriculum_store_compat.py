from __future__ import annotations

from pathlib import Path


def test_get_curriculum_ignores_yaml_only_course(tmp_path: Path, monkeypatch):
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

    assert curriculum is None


def test_migration_script_converts_legacy_yaml_to_validated_facts():
    from scripts.migrate_legacy_course_facts import convert

    curriculum = {
        "environment": "本机终端",
        "nodes": [
            {"id": "first.lesson", "title": "第一课", "kind": "概念", "objective": "能完成第一课"},
            {"id": "second.lesson", "title": "第二课", "kind": "实操", "objective": "能运行第二课", "practice": "运行脚本并记录输出"},
        ],
    }
    facts = convert(curriculum, {"name": "旧课程", "goal": "完成旧课程的目标"}, "legacy-course")
    assert facts.contract.lessons == 2
    assert facts.contract.must_have == ["第一课", "第二课"]
    assert facts.curriculum()["nodes"][0]["id"] == "first.lesson"
    assert facts.plan.capabilities[1].verification == "artifact_evidence"
    # JSON round-trip must stay valid under the current schema.
    from app import course_facts
    reloaded = course_facts.CourseFacts.model_validate_json(facts.model_dump_json())
    assert reloaded.version == course_facts.VERSION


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


def test_migrated_legacy_lessons_stay_readable_with_integrity_manifest(tmp_path: Path):
    from app import course_compiler
    from scripts.migrate_legacy_course_facts import migrate_subject

    subject = tmp_path / "legacy-course"
    (subject / "lessons").mkdir(parents=True)
    (subject / "curriculum.yaml").write_text(
        "nodes:\n  - id: first.lesson\n    title: 第一课\n    kind: 概念\n    objective: 能完成第一课\n",
        encoding="utf-8",
    )
    lesson = subject / "lessons" / "0001-first.lesson.md"
    lesson.write_text("# 第一课\n\n旧课程正文\n", encoding="utf-8")

    result = migrate_subject(subject, apply=True)

    assert result.startswith("migrated")
    assert (subject / "manifests" / "first.lesson.json").is_file()
    assert course_compiler.verified(subject, 1, "first.lesson")
    lesson.write_text("# 第一课\n\n被篡改的正文\n", encoding="utf-8")
    assert not course_compiler.verified(subject, 1, "first.lesson")


def test_auto_upgrade_preserves_backup_progress_and_skips_second_run(tmp_path, monkeypatch):
    from app import course_upgrade as upgrade, curriculum_store as cs
    from app.routers.courses import upgrade_courses

    monkeypatch.setattr(cs, "workspace_dir", lambda: tmp_path)
    root = cs.subjects_dir()
    old = root / "old"
    old.mkdir(parents=True)
    (old / "curriculum.yaml").write_text("nodes: [{id: intro, title: 入门, status: 初步理解}]", encoding="utf-8")
    progress = "nodes: {intro: {status: 能独立应用, notes: 保留笔记}}"
    (old / "progress.yaml").write_text(progress, encoding="utf-8")
    broken = root / "broken"
    broken.mkdir()
    (broken / "curriculum.yaml").write_text("nodes: []")
    results = {item["course"]: item for item in upgrade_courses()["results"]}
    assert "error" in results["broken"]
    assert (broken / "curriculum.yaml").read_text() == "nodes: []"
    backup = Path(results["old"]["backup"])
    assert (backup / "progress.yaml").read_text(encoding="utf-8") == progress
    assert not (old / "curriculum.yaml").exists()
    assert upgrade.read_yaml(old / "progress.yaml")["nodes"]["intro"] == {"status": "已学完", "notes": "保留笔记"}
    before = (old / "progress.yaml").stat().st_mtime_ns
    assert [item["course"] for item in upgrade_courses()["results"]] == ["broken"]
    assert (old / "progress.yaml").stat().st_mtime_ns == before


def test_backup_failure_and_interrupted_swap_keep_original(tmp_path, monkeypatch):
    from app import course_upgrade as upgrade

    root = tmp_path / "subjects"
    old = root / "sample"
    old.mkdir(parents=True)
    raw = b"nodes: [{id: intro}]"
    (old / "curriculum.yaml").write_bytes(raw)
    with monkeypatch.context() as patch:
        patch.setattr(upgrade.filecmp, "cmp", lambda *args, **kwargs: False)
        assert "error" in upgrade.upgrade_workspace(root)["results"][0]
    assert (old / "curriculum.yaml").read_bytes() == raw
    rename = Path.rename

    def fail_install(path, dest):
        if path.parent.name == "staging":
            raise OSError("interrupted")
        return rename(path, dest)

    with monkeypatch.context() as patch:
        patch.setattr(Path, "rename", fail_install)
        assert "interrupted" in upgrade.upgrade_workspace(root)["results"][0]["error"]
    assert (old / "curriculum.yaml").read_bytes() == raw
    old.rename(upgrade.backup_dir(root) / "sample.pending")
    assert "backup" in upgrade.upgrade_workspace(root)["results"][0]
    assert upgrade.upgrade_workspace(root)["results"] == []



def test_upgrade_endpoint_isolates_workspace_and_rejects_corrupt_manifest(tmp_path, client, monkeypatch):
    import json
    from app import course_facts, course_upgrade, curriculum_store

    monkeypatch.setattr(curriculum_store, "workspace_dir", lambda: tmp_path)
    subject = curriculum_store.subjects_dir() / "example"
    (subject / "manifests").mkdir(parents=True)
    (subject / "curriculum.yaml").write_text("nodes: [{id: intro}]")
    marker = subject / course_upgrade.MARKER
    marker.write_text(json.dumps({"version": 1, "facts_hash": "invalid", "artifacts": {}}))
    response = client.post("/api/course-upgrades")
    assert response.status_code == 200
    assert "error" in response.json()["results"][0]
    assert course_facts.load(subject) is None
    assert marker.exists()
    marker.unlink()
    result = client.post("/api/course-upgrades").json()["results"][0]
    assert Path(result["backup"]).joinpath("curriculum.yaml").is_file()
    assert client.post("/api/course-upgrades").json() == {"results": []}
