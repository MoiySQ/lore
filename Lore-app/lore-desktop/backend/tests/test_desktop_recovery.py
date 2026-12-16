from __future__ import annotations

from fastapi.testclient import TestClient

from app import storage
from app.desktop_app import app
from app.routers import chat
from app.scope import account_id
from app.services.grading import verify_criteria


def test_desktop_edit_failure_preserves_original_attachment_and_messages(monkeypatch):
    provider = {"id": "local-test", "base_url": "https://fixture.invalid", "model": "test", "api_key": "fake"}
    monkeypatch.setattr(chat, "get_active_provider", lambda: provider)
    monkeypatch.setattr(chat, "is_fixture_mode", lambda: False)
    monkeypatch.setattr(chat, "supports_tools", lambda _: False)
    outgoing = []

    async def fake_stream(provider, messages, **kwargs):
        outgoing.append(messages)
        yield "新答复"
        if len(outgoing) == 1:
            raise RuntimeError("fixture disconnected after text")

    monkeypatch.setattr(chat, "stream_chat", fake_stream)
    with TestClient(app) as client:
        attachment = client.post("/api/uploads", files={"file": ("test.txt", "私有附件", "text/plain")}).json()["id"]
        token = account_id.set("local")
        try:
            session = storage.create_session()
            sid = session["id"]
            materialized = chat._materialize_attachments(sid, chat._resolve_attachments(sid, [attachment]))
            attachment_meta = {key: materialized[0][key] for key in ("id", "kind", "filename", "size")}
            for position in range(5):
                attachments = [attachment_meta] if position == 2 else None
                storage.add_message(sid, "user", f"问题 {position}", attachments=attachments)
                storage.add_message(sid, "assistant", f"答复 {position}")
        finally:
            account_id.reset(token)
        original = client.get(f"/api/sessions/{sid}").json()["messages"]
        payload = {"session_id": sid, "message": "重发问题", "replace_from": 2}
        path = "/api/chat/stream"
        first = client.post(path, json=payload)
        assert first.status_code == 412 and not outgoing
        payload["current_turn_recipient"] = first.json()["recipient"]["confirmation"]
        failed = client.post(path, json=payload)
        assert "event: error" in failed.text
        assert client.get(f"/api/sessions/{sid}").json()["messages"] == original
        recovery = client.get(f"/api/sessions/{sid}/edit-draft").json()
        assert recovery == {"index": 2, "text": "重发问题", "attachments": []}
        assert client.get(f"/api/uploads/{attachment}/file").status_code == 200
        result = client.post(path, json=payload)
        assert "event: done" in result.text and "event: error" not in result.text
        messages = client.get(f"/api/sessions/{sid}").json()["messages"]
        assert [item["content"] for item in messages] == ["问题 0", "答复 0", "重发问题", "新答复"]
        assert [item["content"] for item in outgoing[0] if item["role"] == "user"] == ["重发问题"]
        assert client.get(f"/api/sessions/{sid}/edit-draft").json() is None
        assert client.get(f"/api/uploads/{attachment}/file").status_code == 404


def test_model_switch_keeps_history_out_of_new_interface(monkeypatch):
    provider = {"id": "provider-a", "base_url": "https://a.invalid", "model": "test", "api_key": "fake"}
    monkeypatch.setattr(chat, "get_active_provider", lambda: provider.copy())
    monkeypatch.setattr(chat, "is_fixture_mode", lambda: False)
    monkeypatch.setattr(chat, "supports_tools", lambda _: False)
    requests = []

    async def stream(provider, messages, **kwargs):
        requests.append((provider["id"], messages))
        yield "固定回复"

    monkeypatch.setattr(chat, "stream_chat", stream)
    with TestClient(app) as client:
        path = "/api/chat/stream"
        file = client.post("/api/uploads", files={"file": ("private.txt", "独有测试附件", "text/plain")}).json()["id"]
        first = client.post(path, json={"message": "原始对话", "attachment_ids": [file]})
        assert "event: done" in first.text
        sid = next(item["id"] for item in client.get("/api/sessions").json() if item["title"] == "原始对话")
        provider.update(id="provider-b", base_url="https://b.invalid")
        payload = {"session_id": sid, "message": "新模型收到的首轮"}
        approval = client.post(path, json=payload)
        assert approval.status_code == 412
        assert len(requests) == 1
        assert approval.json()["recipient"]["base_url"] == "https://b.invalid"
        confirmed = client.post(path, json={
            **payload, "current_turn_recipient": approval.json()["recipient"]["confirmation"],
        })
        assert "event: done" in confirmed.text
        assert "event: done" in client.post(path, json={**payload, "message": "新模型后续对话"}).text
        for current_provider, messages in requests[1:]:
            assert current_provider == "provider-b"
            assert "独有测试附件" not in str(messages)
            assert "原始对话" not in str(messages)


def test_strict_grading_requires_every_criterion_and_a_verifiable_quote():
    points = ["解释变量", "提供例子"]
    answer = "变量保存值，例如 x=1"
    first = {"id": 1, "met": True, "quote": "变量保存值"}
    second = {"id": 2, "met": True, "quote": "x=1"}
    for checks in ["变量", [], [first], [first, {**second, "quote": "不存在的文本"}],
                   [first, {**second, "quote": ""}]]:
        result = verify_criteria({"criteria_checks": checks}, points, answer)
        assert result["needs_review"] and result["verdict"] != "通过"
    assert verify_criteria({"criteria_checks": [first, second]}, points, answer)["verdict"] == "通过"
