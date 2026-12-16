from __future__ import annotations

from fastapi.testclient import TestClient
from app.llm import fixture_guided_curriculum
from app.main import app
from app import course_planning


def test_learning_intent(tmp_path, monkeypatch):
    calls = []
    dispatch = course_planning.roles.dispatch_role

    async def record_call(provider, route, values, **kwargs):
        calls.append(kwargs["fixture_kind"])
        return await dispatch(provider, route, values, **kwargs)

    monkeypatch.setattr(course_planning.roles, "dispatch_role", record_call)
    with TestClient(app) as client:
        url = "/api/courses/learn"
        params = {"workspace": str(tmp_path)}
        assert client.post(url, params=params, json={"goal":"  "}).status_code == 422
        res = client.post(url, params=params, json={"goal":"网络如何通信？"})
        assert res.status_code == 200, res.text
        data = res.json()
        assert data["summary"]["name"] == "网络原理入门"
        assert calls == ["course_plan"]
        assert len(data["curriculum"]["nodes"]) > 0
        assert len(client.get("/api/courses", params=params).json()) == 1
        first = data["curriculum"]["nodes"][0]["id"]
        slug = data["summary"]["slug"]
        assert client.post(f"/api/courses/{slug}/nodes/{first}/start-learning", params=params).is_success
        today = client.get("/api/home/today", params=params).json()
        assert today["course"]["slug"] == slug
        assert today["lesson"]["id"] == first
        assert today["lesson"]["status"] == "学习中"


def test_invalid_plan_creates_nothing(tmp_path, monkeypatch):
    async def invalid(*args, **kwargs):
        return {}
    monkeypatch.setattr(course_planning.roles, "dispatch_role", invalid)
    with TestClient(app) as client:
        params = {"workspace": str(tmp_path)}
        res = client.post("/api/courses/learn", params=params, json={"goal":"自学"})
        assert res.status_code == 502
        assert not client.get("/api/courses", params=params).json()


def test_ai_outline_repairs_first_lesson_before_saving(tmp_path, monkeypatch):
    prompts = []

    async def draft(_provider, _role, prompt, **_kwargs):
        prompts.append(prompt)
        data = fixture_guided_curriculum()
        if len(prompts) == 1:
            data["nodes"].reverse()
        return {"data": data, "report": {"brief": {
            "name": "网络入门", "purpose": "解释网络分层",
            "environment": {"tool": "浏览器网络面板", "compatibility": "Chromium",
                            "verification": "刷新页面，查看请求状态"},
        }}}

    monkeypatch.setattr(course_planning.roles, "dispatch_role", draft)
    with TestClient(app) as client:
        response = client.post("/api/courses/learn", params={"workspace": str(tmp_path)}, json={"goal": "网络"})
        assert response.is_success, response.text
        assert len(prompts) == 2
        assert "首轮检查发现的问题" in prompts[1]
        assert response.json()["curriculum"]["nodes"][0]["id"] == "demo.intro"
