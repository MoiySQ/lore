from __future__ import annotations

import json
from uuid import UUID

import pytest
from fastapi import HTTPException

from app import config, course_archive, course_facts, course_jobs, curriculum_store as cs, learning_activity
from app.course_fixtures import fixture
from app.scope import account_id


def test_repeated_archive_and_restore_maintain_metadata_and_course(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    root = tmp_path / "archive"
    course = tmp_path / "course"
    course.mkdir()
    (course / "notes.md").write_text("local course", encoding="utf8")
    monkeypatch.setattr(cs, "subject_dir", lambda _: course)
    monkeypatch.setattr(course_archive, "_root", lambda: root)
    monkeypatch.setattr(course_archive, "_invalidate_exports", lambda _: None)
    monkeypatch.setattr(course_archive, "_course_summary", lambda slug: {"name": "fixture", "slug": slug})
    course_jobs.initialize()
    token = account_id.set("local")
    try:
        for _ in range(10):
            identifier = course_archive.archive("fixture")["archive_id"]
            course_archive.restore(UUID(identifier))
        assert list(root.iterdir()) == []
        identifier = course_archive.archive("fixture")["archive_id"]
        directory = root / identifier
        course.mkdir()
        with pytest.raises(HTTPException) as exists:
            course_archive.restore(UUID(identifier))
        assert exists.value.status_code == 409
        course.rmdir()
        marker = directory / "extra.txt"
        marker.write_text("keep me", encoding="utf8")
        course_archive.restore(UUID(identifier))
        assert marker.read_text(encoding="utf8") == "keep me"
        assert (course / "notes.md").is_file()
        assert not (directory / "course.json").exists()
        residual = directory / "course.json"
        residual.write_text(json.dumps({"id": identifier}), encoding="utf8")
        assert course_archive.orphaned_metadata(root) == [residual] and residual.exists()
    finally:
        account_id.reset(token)


def test_archive_retries_windows_sharing_violation_and_can_be_deleted(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    course = tmp_path / "subjects" / "fixture"
    course.mkdir(parents=True)
    (course / "subject.yaml").write_text("name: fixture\n", encoding="utf8")
    contract = course_facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    facts = course_facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    (course / course_facts.FILE).write_bytes(course_facts.canonical(facts).encode())
    monkeypatch.setattr(cs, "subject_dir", lambda _: course)
    monkeypatch.setattr(course_archive.storage, "list_sessions", lambda: [])
    monkeypatch.setattr(course_archive, "_invalidate_exports", lambda _: None)
    rename = course_archive.os.rename
    attempts = 0

    def briefly_locked(source, destination):
        nonlocal attempts
        attempts += 1
        if attempts == 1:
            error = PermissionError("sharing violation")
            error.winerror = 32
            raise error
        rename(source, destination)

    monkeypatch.setattr(course_archive.os, "rename", briefly_locked)
    course_jobs.initialize()
    token = account_id.set("local")
    try:
        with learning_activity.database() as db:
            db.executemany("INSERT INTO positions VALUES (?, 'intro', 1)", [("fixture",), ("keep",)])
        identifier = UUID(course_archive.archive("fixture")["archive_id"])
        assert attempts >= 2 and not course.exists()
        assert course_archive.delete_archived(identifier) == {"ok": True}
        assert course_archive.list_archived() == {"items": []}
        assert set(learning_activity.positions()) == {"keep"}
    finally:
        account_id.reset(token)
