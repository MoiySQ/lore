from __future__ import annotations

from types import SimpleNamespace

from fastapi.testclient import TestClient

from app import course_estimate, course_facts, course_jobs, course_runtime
from app.desktop_app import app


def _contract() -> course_facts.LearningContract:
    return course_facts.LearningContract(
        subject="网络原理",
        level="零基础",
        environment="隔离测试环境",
        deliverable="完成两个网络任务",
        must_have=["理解分层", "会抓包分析"],
        acceptance=["提交结果", "说明过程"],
        lessons=2,
        minutes_per_lesson=45,
    )


def _intent(**overrides):
    values = dict(
        goal="学习网络原理，共2课", level="自动判断", web_search=False,
        depth="自动", contract=_contract(), budget_usd=None, all_lessons=True,
    )
    values.update(overrides)
    return SimpleNamespace(**values)


def test_estimate_uses_the_same_planning_strategy_as_generation():
    contract = _contract()
    full = course_estimate.estimate_course(_intent(), contract, model="deepseek-v4.1-flash-1214")
    assert full["ready"] is True
    assert full["lesson_count"] == 2
    assert full["lessons_generated"] == 2
    assert full["all_lessons"] is True
    assert full["requests"] == 5 + 2 * 12
    assert full["prompt_tokens"] == 90_000 + 2 * 95_000
    assert full["completion_tokens"] == 16_000 + 2 * 5_000
    assert full["pricing_status"] == "estimated"
    assert full["currency"] == "USD"
    assert 0 < full["cost_usd_low"] < full["cost_usd_expected"] < full["cost_usd_high"]
    assert full["duration_seconds_low"] < full["duration_seconds_high"]

    first = course_estimate.estimate_course(_intent(all_lessons=False), contract, model="deepseek-v4.1-flash-1214")
    assert first["lessons_generated"] == 1
    assert first["requests"] == 5 + 12
    assert first["prompt_tokens"] == 90_000 + 95_000
    assert first["cost_usd_expected"] < full["cost_usd_expected"]


def test_estimate_without_price_is_token_only():
    unknown = course_estimate.estimate_course(_intent(), _contract(), model="custom-unknown-model")
    assert unknown["pricing_status"] == "token_only"
    assert unknown["cost_usd_expected"] is None
    assert unknown["cost_usd_low"] is None
    assert unknown["prompt_tokens"] > 0


def test_estimate_without_contract_reports_not_ready(monkeypatch, tmp_path):
    monkeypatch.setattr(course_jobs, "database_path", lambda: tmp_path / "jobs.sqlite3")
    monkeypatch.setattr(course_runtime, "cache_path", lambda: tmp_path / "cache.sqlite3")
    with TestClient(app) as client:
        response = client.post("/api/course-jobs/estimate", json={"goal": "学习网络原理", "all_lessons": True})
    assert response.status_code == 200
    assert response.json()["ready"] is False


def test_estimate_endpoint_matches_contract_and_model(monkeypatch, tmp_path):
    monkeypatch.setattr(course_jobs, "database_path", lambda: tmp_path / "jobs.sqlite3")
    monkeypatch.setattr(course_runtime, "cache_path", lambda: tmp_path / "cache.sqlite3")
    monkeypatch.setattr(course_jobs, "job_provider", lambda model: {"model": "deepseek-v4.1-flash-1214"})
    payload = {
        "goal": "学习网络原理，共2课", "web_search": False, "all_lessons": True,
        "contract": _contract().model_dump(mode="json"),
    }
    with TestClient(app) as client:
        response = client.post("/api/course-jobs/estimate", json=payload)
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["ready"] is True
    assert body["lesson_count"] == 2
    assert body["lessons_generated"] == 2
    assert body["model"] == "deepseek-v4.1-flash-1214"
    assert body["pricing_status"] == "estimated"
    assert body["assumptions"]


def test_public_metrics_reports_safe_cost_by_stage():
    metrics = {
        "total_tokens": 1000, "requests": 4,
        "calls": [
            {"role": "contract", "ms": 1000, "estimated_cost_usd": 0.01},
            {"role": "reverse_outline", "ms": 500, "estimated_cost_usd": 0.02},
            {"role": "explain", "ms": 2000, "estimated_cost_usd": 0.03},
            {"role": "review", "ms": 1500, "estimated_cost_usd": None},
        ],
    }
    public = course_jobs._public_metrics(metrics)
    stages = public["cost_by_stage"]
    assert stages["design"] == {"requests": 2, "seconds": 1.5, "estimated_cost_usd": 0.03}
    assert stages["lessons"] == {"requests": 1, "seconds": 2.0, "estimated_cost_usd": 0.03}
    assert stages["review"] == {"requests": 1, "seconds": 1.5, "estimated_cost_usd": None}
    assert "calls" not in public
