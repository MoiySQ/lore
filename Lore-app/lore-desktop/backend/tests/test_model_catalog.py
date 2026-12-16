from __future__ import annotations

import asyncio

from fastapi.testclient import TestClient

from app import model_catalog as catalog
from app.main import app
from app.routers import settings_router


def test_catalog_uses_protocol_paths_and_paginates(monkeypatch):
    monkeypatch.delenv("STUDYMATE_ORIGIN", raising=False)
    assert catalog.endpoint("https://example.org/proxy/v1/chat/completions", "openai_chat") == "https://example.org/proxy/v1/models"
    assert catalog.endpoint("https://example.org", "openai_responses") == "https://example.org/v1/models"
    url = catalog.endpoint("https://example.org", "anthropic")
    requests = []

    def upstream(request):
        requests.append(request)
        assert request.headers["x-api-key"] == "fixture-secret"
        assert request.headers["anthropic-version"]
        if not request.url.params.get("after_id"):
            return catalog.httpx.Response(200, json={"data": [{"id": "b"}], "has_more": True, "last_id": "b"})
        assert request.url.params["after_id"] == "b"
        return catalog.httpx.Response(200, json={"data": [{"id": "b"}, {"id": "a", "display_name": "Alpha"}]})

    monkeypatch.setattr(catalog, "_raw_client", lambda _: catalog.httpx.AsyncClient(transport=catalog.httpx.MockTransport(upstream)))
    assert asyncio.run(catalog.list_models(url, "anthropic", "fixture-secret")) == {
        "models": [{"id": "a", "display_name": "Alpha"}, {"id": "b", "display_name": ""}],
        "truncated": False,
    }
    assert len(requests) == 2


def test_catalog_binds_saved_key_to_endpoint(monkeypatch):
    provider = {"id": "p", "base_url": "https://example.org/v1", "api_format": "openai_chat", "api_key": "fixture-secret"}
    monkeypatch.setattr(settings_router, "load_settings", lambda: {"providers": [provider]})

    async def upstream(url, api_format, api_key):
        assert url == "https://example.org/v1/models"
        assert api_key == "fixture-secret"
        return {"models": [], "truncated": False}

    monkeypatch.setattr(catalog, "list_models", upstream)
    with TestClient(app) as client:
        payload = {"provider_id": "p", "base_url": provider["base_url"], "api_key": "********"}
        assert client.post("/api/settings/models", json=payload).json() == {"models": [], "truncated": False}
        assert client.post("/api/settings/models", json={**payload, "base_url": "https://other.example/v1"}).status_code == 422
