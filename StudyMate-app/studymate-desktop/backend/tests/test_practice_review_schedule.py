from __future__ import annotations

from datetime import date, timedelta
from uuid import uuid4

from app import config, learning_activity as practice
from app.scope import account_id


def test_review_intervals_and_question_version(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    token = account_id.set("local")
    first = date(2026, 12, 15)
    current = first

    class Clock(date):
        @classmethod
        def today(cls):
            return current

    monkeypatch.setattr(practice, "date", Clock)
    identifier = uuid4()
    operation = str(identifier)
    version = "0" * 64
    key = "fixture", "first", version, "check#0"
    question = {"q": "测试题", "opts": ["正确", "错误"], "ans": 0, "why": "测试解析"}
    monkeypatch.setattr(practice, "bank", lambda *_: (version, {"check#0": question}))
    try:
        practice.submit(*key[:2], practice.SubmissionInput(
            operation=identifier, version=version, question=key[-1], expected_revision=0, value="1",
        ))
        assert practice.save_practice_review(*key[:2], identifier)["id"] == operation
        assert practice.save_practice_review(*key[:2], identifier)["id"] == operation
        assert len(practice._review_rows()) == 1
        assert not practice.due_reviews({"fixture"})
        for elapsed, interval in [(1, 3), (4, 7), (11, None)]:
            current = first + timedelta(days=elapsed)
            assert len(practice.due_reviews({"fixture"})) == 1
            with practice.database() as db:
                practice.advance_review(db, key, {"correct": True}, operation)
                due = db.execute("SELECT due_on FROM practice_reviews WHERE id=?", (operation,)).fetchone()[0]
            assert due == ((current + timedelta(days=interval)).isoformat() if interval else None)
        practice.update_practice_review(identifier, "reopen")
        practice.update_practice_review(identifier, "close")
        current = first + timedelta(days=30)
        assert not practice.due_reviews({"fixture"})
        monkeypatch.setattr(practice, "bank", lambda *_: ("1" * 64, {"check#0": question}))
        assert practice._review_rows()[0]["stale"]
    finally:
        account_id.reset(token)


def test_late_feedback_is_saved_without_changing_latest_review(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(practice, "bank", lambda *_: ("0" * 64, {"check#0": {"q": "测试预测"}}))
    key = "fixture", "first", "0" * 64, "check#0"
    for reverse in (False, True):
        token = account_id.set("local" if reverse else "other")
        try:
            older, newer = uuid4(), uuid4()
            with practice.database() as db:
                db.execute(
                    """INSERT INTO practice_reviews (id,slug,node,content,question,prompt,mistake,explanation,due_on)
                       VALUES ('card',?,?,?,?,'预测','旧回答','说明',?)""", (*key, date.today().isoformat())
                )
                for operation in (older, newer):
                    db.execute("INSERT INTO submissions VALUES (?,?,?,?,?,'\"answer\"','{\"kind\":\"prediction\"}')",
                               (str(operation), *key))
            attempts = [(older, False), (newer, True)]
            for operation, matched in reversed(attempts) if reverse else attempts:
                practice.prediction_review(*key[:2], operation, practice.PredictionReviewInput(matched=matched))
            practice.prediction_review(*key[:2], newer, practice.PredictionReviewInput(matched=True))
            with practice.database() as db:
                assert [practice.record(row)["feedback"]["matched"] for row in
                        db.execute("SELECT * FROM submissions ORDER BY rowid")] == [False, True]
                assert tuple(db.execute("SELECT stage,due_on FROM practice_reviews").fetchone()) == (
                    1, (date.today() + timedelta(days=3)).isoformat()
                )
        finally:
            account_id.reset(token)


def test_new_wrong_attempt_reopens_card_but_replays_do_not(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    key = "fixture", "first", "0" * 64, "check#0"
    monkeypatch.setattr(practice, "bank", lambda *_: (key[2], {key[3]: {
        "q": "测试题", "opts": ["A", "B", "C"], "ans": 0,
    }}))
    token = account_id.set("local")
    try:
        first, second, third = uuid4(), uuid4(), uuid4()
        for revision, (operation, answer) in enumerate(((first, "1"), (second, "2"), (third, "1"))):
            practice.submit(*key[:2], practice.SubmissionInput(
                operation=operation, version=key[2], question=key[3], expected_revision=revision, value=answer,
            ))
            card = practice.save_practice_review(*key[:2], operation)
            assert card["id"] == str(first) and not card["closed"]
            assert practice._review_rows()[0]["mistake"] == ("C" if answer == "2" else "B")
            if revision == 0:
                practice.update_practice_review(first, "close")
                assert practice.save_practice_review(*key[:2], first)["closed"]
            elif revision == 1:
                with practice.database() as db:
                    db.execute("UPDATE practice_reviews SET stage=3, due_on=NULL")
                assert practice.save_practice_review(*key[:2], first)["due_on"] is None
        assert len(practice._review_rows()) == 1
    finally:
        account_id.reset(token)


def test_open_feedback_returning_late_keeps_newer_schedule(monkeypatch, tmp_path):
    import asyncio
    import json

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    key = "fixture", "first", "0" * 64, "check#0"
    monkeypatch.setattr(practice, "bank", lambda *_: (key[2], {key[3]: {
        "kind": "开放题", "q": "Explain", "criteria": "Evidence",
    }}))
    older, newer = uuid4(), uuid4()
    token = account_id.set("local")
    try:
        with practice.database() as db:
            db.execute(
                """INSERT INTO practice_reviews (id,slug,node,content,question,prompt,mistake,explanation,due_on)
                   VALUES ('card',?,?,?,?,'Question','Wrong','Explanation',?)""", (*key, date.today().isoformat())
            )
            for operation, answer in [(older, "old"), (newer, "new")]:
                db.execute("INSERT INTO submissions VALUES (?,?,?,?,?,?,NULL)", (str(operation), *key, json.dumps(answer)))

        async def grades_return_in_reverse():
            started, release = asyncio.Event(), asyncio.Event()

            async def grade(request, **_):
                if request.answer == "old":
                    started.set()
                    await release.wait()
                    return {"verdict": "不通过"}
                return {"verdict": "通过"}

            monkeypatch.setattr(practice, "grade_attempt", grade)
            first = asyncio.create_task(practice.feedback(*key[:2], older))
            await started.wait()
            try:
                assert (await practice.feedback(*key[:2], newer))["feedback"]["verdict"] == "通过"
            finally:
                release.set()
            assert (await first)["feedback"]["verdict"] == "不通过"

        asyncio.run(grades_return_in_reverse())
        assert practice._review_rows()[0]["stage"] == 1
    finally:
        account_id.reset(token)
