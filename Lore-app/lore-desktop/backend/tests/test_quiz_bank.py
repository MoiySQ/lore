from __future__ import annotations

import json
from contextlib import nullcontext
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app import config, curriculum_store as cs, learning_activity as practice
from app.quiz_bank import quiz_items
from app.routers.lessons import get_quiz
from app.scope import account_id


def test_practice_drafts_are_loaded_once_for_the_current_lesson(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(practice, "require_node", lambda *_: ({"title": "测试课"}, 1))
    items = {key: {"id": key, "q": key} for key in ("one", "two", "three")}
    monkeypatch.setattr(practice, "bank", lambda *_: ("v2", items))
    token = account_id.set("local")
    try:
        with practice.database() as db:
            db.executemany("INSERT INTO drafts VALUES ('fixture','first',?,?,?,?)", [
                ("v2", "one", 2, "A"), ("v1", "two", 4, "old"), ("v2", "removed", 1, "unused"),
            ])
            statements = []
            db.set_trace_callback(statements.append)
            monkeypatch.setattr(practice, "database", lambda: nullcontext(db))
            state = practice.practice_state("fixture", "first")
        assert state["drafts"] == {
            "one": {"value": "A", "revision": 2}, "two": {"value": "", "revision": 0},
            "three": {"value": "", "revision": 0},
        }
        assert state["history"] == [{"kind": "draft", "question": "two", "value": "old"}]
        # One read for the current lesson, one for history, independent of question count.
        assert len([sql for sql in statements if "FROM drafts" in sql]) == 2
    finally:
        account_id.reset(token)


def test_overlapping_lesson_ids_do_not_share_questions(monkeypatch, tmp_path):
    slug = "fixture"
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    nodes = [{"id": "basics"}, {"id": "python-basics"}]
    monkeypatch.setattr(cs, "subject_dir", lambda _: tmp_path)
    monkeypatch.setattr(cs, "get_subject", lambda _: {"name": slug})
    monkeypatch.setattr(cs, "get_curriculum", lambda _: {"nodes": nodes})
    lessons = tmp_path / "lessons"
    lessons.mkdir()

    def quiz(filename, correct):
        (lessons / filename).write_text(json.dumps({
            "intro": [{"q": filename, "opts": ["A", "B"], "ans": correct}],
        }), encoding="utf8")

    (lessons / "0001-basics.md").write_text("basics", encoding="utf8")
    (lessons / "0002-python-basics.md").write_text("python-basics", encoding="utf8")
    quiz("0001-basics.quiz.json", 0)
    version, _ = practice.bank(slug, "basics")
    quiz("0002-python-basics.quiz.json", 1)
    assert practice.bank(slug, "basics")[0] == version
    assert [item["ans"] for item in get_quiz(slug, "basics")["items"]] == [0]
    assert [item["ans"] for item in get_quiz(slug, "python-basics")["items"]] == [1]
    token = account_id.set("local")
    try:
        draft = practice.put_draft(slug, "basics", practice.DraftInput(
            question="intro#0", version=version, value="0", expected_revision=0,
        ))
        quiz("0002-python-basics.quiz.json", 0)
        result = practice.submit(slug, "basics", practice.SubmissionInput(
            operation=uuid4(), question="intro#0", version=version, value="0", expected_revision=draft["revision"],
        ))
        assert result["result"]["feedback"]["correct"] is True
    finally:
        account_id.reset(token)

    nodes.reverse()
    assert quiz_items(slug, "basics", 2)[0]["q"] == "0001-basics.quiz.json"
    assert practice.bank(slug, "basics")[0] == version
    quiz("0003-basics.quiz.json", 1)
    with pytest.raises(HTTPException) as conflict:
        quiz_items(slug, "basics", 2)
    assert conflict.value.status_code == 409
    (lessons / "0003-basics.quiz.json").unlink()
    (lessons / "0001-basics.quiz.json").unlink()
    assert get_quiz(slug, "basics")["items"] == []
