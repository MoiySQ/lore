from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi import HTTPException

from app import config, learning_activity as practice
from app.scope import account_id


def test_prediction_is_locked_before_recording_and_feedback_is_private(monkeypatch, tmp_path):
    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(practice, "require_node", lambda *_: ({"title": "测试课", "objective": "验证边界"}, 1))
    version = "f" * 64
    question = {"id": "anchor#0", "anchor": "anchor", "q": "预测结果",
                "kind": "预测验证", "预测": "预期是 2", "比对": "对照实测"}
    monkeypatch.setattr(practice, "bank", lambda *_: (version, {question["id"]: question}))
    token = account_id.set("local")
    fields = {"question": question["id"], "version": version}
    where = ("fixture", "first")
    operation = uuid4()

    def write(revision, *, prediction="我猜是 2", observation="", comparison="", locked=True):
        value = json.dumps({"kind": "prediction", "prediction": prediction, "observation": observation,
                            "comparison": comparison, "locked": locked})
        return practice.DraftInput(**fields, expected_revision=revision, value=value)

    try:
        public = practice.practice_state(*where)["items"][0]
        assert public == {key: question[key] for key in ("id", "anchor", "q", "kind")}
        with pytest.raises(HTTPException, match="先单独保存并锁定预测"):
            practice.put_draft(*where, write(0, observation="得到 2"))
        locked = practice.put_draft(*where, write(0))
        assert locked["revision"] == 1
        with pytest.raises(HTTPException, match="预测已经锁定"):
            practice.put_draft(*where, write(1, prediction="改了预测"))
        with pytest.raises(HTTPException, match="请填写预测、实测结果和比对说明"):
            practice.submit(*where, practice.SubmissionInput(**write(1).model_dump(), operation=operation))
        payload = practice.SubmissionInput(**write(1, observation="得到 2", comparison="一致").model_dump(),
                                           operation=operation)
        result = practice.submit(*where, payload)
        assert result["draft"]["value"] == ""
        assert result["result"]["feedback"]["prediction_guide"] == "预期是 2"
        assert practice.submit(*where, payload)["result"] == result["result"]
        review = practice.PredictionReviewInput(matched=False)
        assert practice.prediction_review(*where, operation, review)["feedback"]["matched"] is False
        assert practice.prediction_review(*where, operation, review)["feedback"]["matched"] is False
        assert practice.save_practice_review(*where, operation)["id"] == str(operation)
        assert "JSON" not in practice.get_practice_reviews()["items"][0]["mistake"]
    finally:
        account_id.reset(token)
