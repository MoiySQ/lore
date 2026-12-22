"""推理档位取值兼容（2026-10-04）。

维护者指出：档位表里其实混着**两种语义**——`low/medium/high/max` 是推理**档位**，而
`disabled/enabled`、`off/on` 是**思考开关**。开关的"开"没有对应档位名，早先实现把它
原样当 `reasoning_effort` 发出去，实测被网关 400（new-api 只认 none/minimal/low/medium/
high/xhigh/max）。本文件锁住归一化行为与"绝不把开关值当档位发"的回归。

Anthropic 侧的已知边界保持不变：认不出的档位名不发思考参数（宁可退回默认，也不 400）。
"""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

from app import llm, model_calling


def _provider(
    variant: str,
    variants: tuple[str, ...] = ("disabled", "enabled"),
    default: str = "enabled",
    enabled: bool = True,
) -> dict:
    return {
        "model": "m",
        "api_format": "openai_chat",
        "reasoning": {
            "enabled": enabled,
            "variants": list(variants),
            "default_variant": default,
        },
        "reasoning_variant": variant,
    }


@pytest.mark.parametrize(
    "variant,expected",
    [
        ("disabled", None),
        ("off", None),
        ("none", None),
        ("false", None),
        ("关闭", None),
        ("enabled", "medium"),
        ("on", "medium"),
        ("开启", "medium"),
        ("默认", "medium"),
    ],
)
def test_switch_values_are_not_sent_as_effort(variant, expected):
    assert llm._openai_reasoning_effort(_provider(variant)) == expected


@pytest.mark.parametrize("variant", ["minimal", "low", "medium", "high", "xhigh", "max"])
def test_tier_values_pass_through(variant):
    assert llm._openai_reasoning_effort(_provider(variant)) == variant


def test_unknown_tier_passes_through_for_openai():
    # 自由档位名照发（自定义网关可能有自己的词表）；Anthropic 认不出则不发思考参数
    assert llm._openai_reasoning_effort(_provider("deep")) == "deep"
    payload = llm._anthropic_payload(_provider("deep"), [{"role": "user", "content": "q"}], False)
    assert "thinking" not in payload
    # 而"开关开"会带上默认档预算（不能因为档位名不是 low/high 就当作没开思考）
    enabled = llm._anthropic_payload(_provider("enabled"), [{"role": "user", "content": "q"}], False)
    assert enabled["thinking"] == {"type": "enabled", "budget_tokens": 8192}


def test_reasoning_off_or_no_variants_sends_nothing():
    assert llm._reasoning_request(_provider("enabled", enabled=False)).enabled is False
    assert llm._reasoning_request(_provider("enabled", variants=())).enabled is False
    assert llm._reasoning_request({"reasoning": None}).enabled is False
    assert llm._openai_reasoning_effort(_provider("enabled", enabled=False)) is None
    assert llm._openai_reasoning_effort(_provider("enabled", variants=())) is None


def test_empty_variant_falls_back_to_model_default():
    # 未显式选择档位 → 用模型声明的 default_variant（这里 default=enabled → 默认档 medium）
    assert llm._openai_reasoning_effort(_provider("")) == "medium"
    # default 是 off 类取值则不思考
    assert llm._openai_reasoning_effort(_provider("", default="disabled")) is None


def test_anthropic_budget_mapping():
    def budget(variant: str) -> int | None:
        request = llm._reasoning_request(_provider(variant))
        if not request.enabled:
            return None
        return llm.ANTHROPIC_THINKING_BUDGETS.get(
            request.effort or llm.DEFAULT_REASONING_EFFORT
        )

    assert budget("disabled") is None
    assert budget("enabled") == 8192
    assert budget("low") == 2048
    assert budget("high") == 24576
    assert budget("deep") is None


def _capture_openai_turn(monkeypatch, provider: dict) -> dict:
    """跑一次 openai turn 并把传给 SDK 的 kwargs 抓出来（用假 client，不外呼）。"""
    captured: dict = {}

    async def create(**kwargs):
        captured.update(kwargs)

        async def empty():
            if False:  # pragma: no cover - 空流
                yield None

        return empty()

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "build_client", lambda _provider: client)
    monkeypatch.setattr(llm, "is_fixture_mode", lambda: False)

    async def drain():
        async for _ in llm._openai_chat_turn(
            provider, [{"role": "user", "content": "q"}], None, None
        ):
            pass

    asyncio.run(drain())
    return captured


def test_openai_turn_sends_default_effort_for_switch_on(monkeypatch):
    """回归：`enabled` 曾被原样当 reasoning_effort 发出去 → 网关 400。"""
    captured = _capture_openai_turn(monkeypatch, _provider("enabled"))
    assert captured["extra_body"] == {"reasoning_effort": "medium"}


def test_openai_turn_omits_reasoning_when_switch_off(monkeypatch):
    captured = _capture_openai_turn(monkeypatch, _provider("disabled"))
    assert "extra_body" not in captured


def test_kimi_k3_omits_unsupported_temperature(monkeypatch):
    captured = _capture_openai_turn(monkeypatch, {"model": "kimi-k3.1-pro", "api_format": "openai_chat"})
    assert "temperature" not in captured


def test_kimi_k3_relay_uses_complete_json_transport():
    from app import provider_adapters

    policy = provider_adapters.resolve({
        "kind": "custom",
        "base_url": "https://relay.example/v1",
        "model": "kimi-k3.1-pro",
    })
    assert policy.json_streaming is False


@pytest.mark.parametrize("route,expected", [
    (role, {"thinking": {"type": "disabled"}})
    for role in ("plan", "review", "contract", "project", "discipline", "teaching",
                 "activities", "explain", "example", "roadmap", "stage_lessons")
] + [("grade", None)])
def test_course_flash_defaults_on_wire(monkeypatch, route, expected):
    provider = {"model": "deepseek-v4.1-flash", "api_format": "openai_chat"}
    captured = {}

    async def create(**kwargs):
        captured.update(kwargs)

        async def stream():
            yield SimpleNamespace(
                choices=[
                    SimpleNamespace(
                        delta=SimpleNamespace(content="ok"), finish_reason="stop"
                    )
                ]
            )

        return stream()

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(llm, "build_client", lambda _: client)
    selected = model_calling.prepare_provider(provider, route).provider
    assert asyncio.run(llm._chat_openai_chat(selected, [{"role": "user", "content": "q"}], True)) == "ok"
    assert captured.get("extra_body") == expected
    assert "_course_effort" not in provider


def test_course_review_has_a_bounded_output_budget():
    provider = {"model": "deepseek-v4.1-flash", "api_format": "openai_chat"}
    selected = model_calling.prepare_provider(provider, "review").provider
    assert selected["max_output_tokens"] == 3600


def test_qualified_deepseek_flash_uses_bounded_course_effort():
    provider = {
        "model": "deepseek-ai/DeepSeek-V4.1-Flash",
        "api_format": "openai_chat",
    }
    selected = model_calling.prepare_provider(provider, "activities").provider
    assert selected["_course_effort"] == "none"
    selected = model_calling.prepare_provider({**provider, "max_output_tokens": 1800}, "review").provider
    assert selected["max_output_tokens"] == 1800
    selected = model_calling.prepare_provider({**provider, "max_output_tokens": 24000}, "review").provider
    assert selected["max_output_tokens"] == 3600


def test_reverse_roles_also_use_bounded_course_effort_for_flash():
    provider = {"model": "deepseek-v4.1-flash", "api_format": "openai_chat"}
    for route in ("reverse_assess", "reverse_outline", "reverse_review"):
        selected = model_calling.prepare_provider(provider, route).provider
        assert selected["_course_effort"] == "none"
        assert "_course_effort" not in provider


def test_custom_deepseek_relay_prefers_complete_structured_response():
    selected = model_calling.prepare_provider(
        {
            "kind": "custom",
            "model": "deepseek-v4.1-flash",
            "base_url": "https://relay.example/v1",
            "api_format": "openai_chat",
        },
        "plan",
    ).provider
    assert selected["_structured_streaming"] is False


def test_course_flash_keeps_explicit_preferences_and_other_models():
    for provider in [
        {"model": "other-flash"},
        {"model": "deepseek-flash", "api_format": "openai_responses"},
        *[{**_provider(variant), "model": "deepseek-flash"} for variant in ("high", "off", "")],
        {**_provider("", default="disabled"), "model": "deepseek-flash"},
    ]:
        for route in ("plan", "review", "contract", "project", "discipline", "teaching", "activities", "explain", "example"):
            selected = model_calling.prepare_provider(provider, route).provider
            assert "_course_effort" not in selected
            assert provider.items() <= selected.items()
