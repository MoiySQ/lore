from __future__ import annotations

from fastapi.testclient import TestClient

from app.desktop_app import app


def test_local_runtime_opens_without_accounts_and_keeps_learning_data():
    with TestClient(app) as first:
        assert first.get("/api/runtime").json()["desktop"] is True
        for action in ("login", "register", "logout"):
            assert first.post("/api/account/" + action).status_code == 404
        response = first.post("/api/sessions", json={"title": "本机学习记录"})
        assert response.is_success, response.text
        session = response.json()
        first.put("/api/sample-progress").raise_for_status()
    with TestClient(app) as reopened:
        assert reopened.get("/api/sessions/" + session["id"]).json()["title"] == "本机学习记录"
        assert reopened.get("/api/sample-progress").json()["complete"] is True
        assert reopened.get("/api/desktop-sync/settings").is_success
