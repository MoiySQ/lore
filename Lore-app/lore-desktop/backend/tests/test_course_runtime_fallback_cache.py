from __future__ import annotations

import asyncio

from app import course_runtime as runtime
from app.course_compiler import Review


def test_fallback_success_is_cached_under_fallback_provider(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    calls = []

    async def reply(provider, messages, **options):
        calls.append(provider["model"])
        if provider["model"] == "primary":
            raise runtime.llm.ProviderTransientError("temporary upstream failure")
        return '{"findings":[]}'

    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    primary = {
        "model": "primary",
        "api_key": "test-key",
        "fallback_candidates": [{"model": "fallback"}],
    }
    first = asyncio.run(runtime.Run().call(primary, "review", {}, Review))
    assert first.findings == []
    assert calls == ["primary", "fallback"]

    runtime._hot.clear()
    second = asyncio.run(runtime.Run().call(primary, "review", {}, Review))
    assert second.findings == []
    # The primary failure is still observed. A fallback response must not be
    # returned as if it belonged to the primary model's cache namespace.
    assert calls == ["primary", "fallback", "primary", "fallback"]


def test_fallback_attempt_cost_is_attributed_to_the_attempt_model(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    priced_models = []

    async def reply(provider, messages, **options):
        if provider["model"] == "primary":
            raise runtime.llm.ProviderTransientError("temporary upstream failure")
        return '{"findings":[]}'

    def estimate(metrics, model):
        priced_models.append(model)
        return {"estimated_cost": 0.001, "pricing_status": "estimated"}

    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    monkeypatch.setattr(runtime.costing, "estimate_metrics", estimate)
    primary = {
        "model": "primary",
        "api_key": "test-key",
        "fallback_candidates": [{"model": "fallback"}],
    }
    asyncio.run(runtime.Run().call(primary, "review", {}, Review))
    assert priced_models == ["primary", "fallback"]
