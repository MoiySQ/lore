from __future__ import annotations

import pytest

from app import course_facts, course_fixtures, course_runtime


@pytest.fixture(autouse=True)
def isolated_cache(monkeypatch, tmp_path):
    monkeypatch.setattr(course_runtime, "cache_path", lambda: tmp_path / "proposals.sqlite3")


def test_learning_intent(tmp_path, monkeypatch, client):
    calls = []
    original = course_fixtures.fixture

    def record(role, payload):
        calls.append(role)
        return original(role, payload)

    monkeypatch.setattr(course_fixtures, "fixture", record)
    url = "/api/courses/learn"
    params = {"workspace": str(tmp_path)}
    for bad in (" ", "共121课", "10至5节"):
        assert client.post(url, params=params, json={"goal": bad}).status_code == 422
    res = client.post(url, params=params, json={"goal": "用 3 课学习网络如何通信？"})
    assert res.status_code == 200, res.text
    data = res.json()
    assert data["summary"]["name"] == "网络原理入门"
    assert calls == ["contract", "reverse_assess", "reverse_outline", "reverse_review"]
    assert len(client.get("/api/courses", params=params).json()) == 1
    nodes = data["curriculum"]["nodes"]
    assert len(nodes) == 3 and nodes[-1]["checkpoint"]["task"]
    slug = data["summary"]["slug"]
    facts = course_facts.load(tmp_path / ".learning" / "subjects" / slug)
    assert facts and facts.curriculum(enriched=True) == data["curriculum"]
    first = nodes[0]["id"]
    assert client.post(f"/api/courses/{slug}/nodes/{first}/start-learning", params=params).is_success
    today = client.get("/api/home/today", params=params).json()
    assert today["course"]["slug"] == slug
    assert today["lesson"]["id"] == first
    assert today["lesson"]["status"] == "学习中"


@pytest.mark.parametrize("repair", [True, False])
def test_plan_requires_valid_order_before_saving(tmp_path, monkeypatch, client, repair):
    original = course_fixtures.fixture
    calls = []

    def draft(role, payload):
        data = original(role, payload)
        calls.append(role)
        if role == "reverse_outline" and (not repair or calls.count(role) == 1):
            data["lessons"][0]["requires"] = [2]
        return data

    monkeypatch.setattr(course_fixtures, "fixture", draft)
    params = {"workspace": str(tmp_path)}
    res = client.post("/api/courses/learn", params=params, json={"goal": "用三节学习网络"})
    expected = ["contract", "reverse_assess", "reverse_outline", "reverse_outline"]
    if repair:
        expected.append("reverse_review")
    assert calls == expected
    if not repair:
        assert res.status_code == 502
        assert not client.get("/api/courses", params=params).json()
    else:
        assert res.is_success, res.text
        assert res.json()["curriculum"]["nodes"][0]["requires"] == []


def test_reverse_engine_error_surfaces_as_readable_422(tmp_path, monkeypatch, client):
    from app import course_reverse

    async def reject(*args, **kwargs):
        raise course_reverse.ReverseError("outline_review", "独立大纲审校仍有 1 个阻断问题")

    monkeypatch.setattr(course_reverse, "plan_with_engine", reject)
    params = {"workspace": str(tmp_path)}
    res = client.post("/api/courses/learn", params=params, json={"goal": "用三节学习网络"})
    assert res.status_code == 422, res.text
    assert res.json()["detail"] == "反推引擎校验未通过（outline_review）：独立大纲审校仍有 1 个阻断问题"
    assert not client.get("/api/courses", params=params).json()
