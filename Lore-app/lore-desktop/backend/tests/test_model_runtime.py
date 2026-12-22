from __future__ import annotations

import asyncio

from app import model_runtime
from app import model_calling
from app import llm, provider_adapters


def test_model_family_matches_vendor_qualified_names():
    assert model_runtime.match_model_family("deepseek-ai/DeepSeek-V4.1-Flash")[0].key == "deepseek"
    assert model_runtime.match_model_family("claude-sonnet-4-5")[0].key == "claude"
    assert model_runtime.match_model_family("moonshot-v1-128k")[0].key == "kimi"
    assert model_runtime.match_model_family("mystery-model", "https://api.deepseek.com")[0].key == "deepseek"
    assert model_runtime.match_model_family("mystery-model", "https://example.com/v1")[0].key == "generic"


def test_course_policy_disables_flash_reasoning_without_overriding_explicit_choice():
    provider = {
        "api_format": "openai_chat",
        "model": "deepseek-ai/DeepSeek-V4.1-Flash",
    }
    selected = model_runtime.course_provider(provider, "activities")
    assert selected["_course_effort"] == "none"
    assert selected["model_family"] == "deepseek"
    explicit = {
        **provider,
        "reasoning": {"enabled": True, "variants": ["high"], "default_variant": "high"},
        "reasoning_variant": "high",
    }
    assert "_course_effort" not in model_runtime.course_provider(explicit, "activities")


def test_probe_uses_cache_and_never_persists_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("LORE_DATA_DIR", str(tmp_path))
    model_runtime.clear_profile_cache()
    calls = []

    async def fake_call(provider, messages, **kwargs):
        calls.append((provider, kwargs))
        return '{"ok":true}'

    provider = {
        "base_url": "https://example.com/v1",
        "api_format": "openai_chat",
        "model": "unknown-model",
        "api_key": "secret-do-not-write",
    }
    first = asyncio.run(model_runtime.probe_model(provider, fake_call))
    second = asyncio.run(model_runtime.probe_model(provider, fake_call))
    assert first["ok"] and not first["cached"]
    assert second["cached"]
    assert len(calls) == 2
    assert "secret-do-not-write" not in (tmp_path / "model_profiles.json").read_text(encoding="utf-8")


def test_reasoning_switch_is_normalized():
    provider = {
        "reasoning": {"enabled": True, "variants": ["disabled", "enabled"], "default_variant": "enabled"},
        "reasoning_variant": "enabled",
    }
    assert model_runtime.reasoning_request(provider).effort is None
    assert model_runtime.openai_reasoning_effort(provider) == "medium"


def test_probe_rejects_non_json_and_does_not_cache(tmp_path, monkeypatch):
    monkeypatch.setenv("LORE_DATA_DIR", str(tmp_path))
    model_runtime.clear_profile_cache()

    async def fake_call(provider, messages, **kwargs):
        return "模型看起来能回答，但不是 JSON"

    provider = {
        "base_url": "https://example.com/v1",
        "api_format": "openai_chat",
        "model": "unknown-model",
        "api_key": "key-a",
    }
    result = asyncio.run(model_runtime.probe_model(provider, fake_call))
    assert result["ok"] is False
    assert result["error_type"] == "InvalidStructuredOutput"
    assert not (tmp_path / "model_profiles.json").exists()


def test_probe_cache_is_scoped_to_api_key(tmp_path, monkeypatch):
    monkeypatch.setenv("LORE_DATA_DIR", str(tmp_path))
    model_runtime.clear_profile_cache()
    calls = []

    async def fake_call(provider, messages, **kwargs):
        calls.append(provider["api_key"])
        return '{"ok":true}'

    base = {
        "base_url": "https://example.com/v1",
        "api_format": "openai_chat",
        "model": "qwen-max",
    }
    assert asyncio.run(
        model_runtime.probe_model({**base, "api_key": "key-a"}, fake_call)
    )["ok"]
    assert asyncio.run(
        model_runtime.probe_model({**base, "api_key": "key-b"}, fake_call)
    )["ok"]
    assert calls == ["key-a", "key-b"]


def test_generation_policy_scales_plan_budget_and_caps_small_roles():
    short = model_calling.policy_for("plan", output_hint={"contract": {"lessons": 4}})
    long = model_calling.policy_for("plan", output_hint={"contract": {"lessons": 120}})
    assert short.max_output_tokens == 3500
    assert long.max_output_tokens == 23400
    assert model_calling.policy_for("review").max_output_tokens == 3600
    # Reverse roles share the completion budget with the model's reasoning
    # stream; a tiny cap yields empty text and a failed outline.
    assert model_calling.policy_for("reverse_assess").max_output_tokens == 9000
    short_reverse = model_calling.policy_for("reverse_outline", output_hint={"contract": {"lessons": 3}})
    long_reverse = model_calling.policy_for("reverse_outline", output_hint={"contract": {"lessons": 120}})
    assert short_reverse.max_output_tokens == 13200
    assert long_reverse.max_output_tokens == 30000
    short_review = model_calling.policy_for("reverse_review", output_hint={"contract": {"lessons": 3}})
    long_review = model_calling.policy_for("reverse_review", output_hint={"contract": {"lessons": 120}})
    assert short_review.max_output_tokens == 18000
    assert long_review.max_output_tokens == 24000


def test_siliconflow_and_relay_use_distinct_deepseek_wire_protocols():
    siliconflow = {"kind": "custom", "base_url": "https://api.siliconflow.cn/v1",
                   "model": "deepseek-ai/DeepSeek-V4-Flash"}
    relay = {"kind": "custom", "base_url": "https://www.buji.cc/v1",
             "model": "deepseek-v4.1-flash"}
    direct = model_calling.prepare_provider(siliconflow, "activities").provider
    proxy = model_calling.prepare_provider(relay, "activities").provider
    assert direct["_structured_streaming"] is True
    assert proxy["_structured_streaming"] is False
    assert model_runtime.chat_options(direct, 100)["extra_body"] == {"enable_thinking": False}
    assert model_runtime.chat_options(proxy, 100)["extra_body"] == {"thinking": {"type": "disabled"}}
    assert model_runtime.chat_options(direct, 100)["max_tokens"] == 100
    assert direct["_unexpected_reasoning_chars"] > 0


def test_siliconflow_effort_maps_to_supported_levels():
    provider = {
        "base_url": "https://api.siliconflow.cn/v1", "model": "deepseek-ai/DeepSeek-V4-Flash",
        "reasoning": {"enabled": True, "variants": ["medium", "max"]},
        "reasoning_variant": "medium",
    }
    assert model_runtime.chat_options(provider, 100)["extra_body"] == {
        "enable_thinking": True, "reasoning_effort": "high",
    }
    assert model_runtime.chat_options({**provider, "reasoning_variant": "max"}, 100)["extra_body"] == {
        "enable_thinking": True, "reasoning_effort": "max",
    }


def test_json_mode_rejection_negotiates_once_and_caches(tmp_path, monkeypatch):
    monkeypatch.setenv("LORE_DATA_DIR", str(tmp_path))
    monkeypatch.setattr(llm, "is_fixture_mode", lambda: False)
    model_runtime.clear_profile_cache()
    calls = []

    async def fake_call(provider, messages, json_mode):
        calls.append(bool(provider.get("_prompt_json_only")))
        if not calls[-1]:
            raise llm.ProviderError("HTTP 400: unsupported response_format", status=400)
        return '{"ok":true}'

    monkeypatch.setattr(llm, "_chat_openai_chat", fake_call)
    provider = {"base_url": "https://relay.example/v1", "model": "m", "api_key": "synthetic",
                "api_format": "openai_chat"}
    messages = [{"role": "user", "content": "Return JSON"}]
    assert asyncio.run(llm.chat_once(provider, messages, json_mode=True, max_attempts=1)) == '{"ok":true}'
    assert model_runtime.resolve_model_profile(provider).supports_json_mode is False
    assert asyncio.run(llm.chat_once(provider, messages, json_mode=True, max_attempts=1)) == '{"ok":true}'
    assert calls == [False, True, True]
    assert not provider_adapters.json_mode_rejected(
        llm.ProviderError("HTTP 502: response_format", status=502)
    )


def test_json_schema_flag_is_distinct_from_json_object_mode():
    provider = {"model": "deepseek-v4.1-flash", "capabilities": {"json_schema_output": False}}
    assert model_runtime.resolve_model_profile(provider).supports_json_mode is True
