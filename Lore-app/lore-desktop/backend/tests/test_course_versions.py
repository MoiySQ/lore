from pathlib import Path

from app import course_plugins, course_versions


def test_course_version_preview_create_and_restore(tmp_path: Path):
    base = tmp_path / "course"
    base.mkdir()
    course_plugins.save(base, course_plugins.CoursePluginState(
        revision=1,
        bindings=[course_plugins.CoursePluginBinding(
            plugin_id="python-runtime", version="1.0.0", lessons=["cap.1"],
            attached_at=1.0,
        )],
    ))
    preview = course_versions.preview(base, [{"plugin_id": "python-runtime", "enabled": False, "lessons": ["cap.1"]}])
    assert preview["affected_lessons"] == ["cap.1"]
    version = course_versions.create(base, preview["changes"], reason="disable test")
    assert version.number == 1
    assert version.progress_mapping["cap.1"] == "cap.1"
    restored = course_versions.restore(base, version.id)
    assert restored.id == version.id
    assert course_plugins.load(base).bindings[0].enabled is False
