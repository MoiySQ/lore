"""Endpoint-specific OpenAI-compatible request policies.

Inspired by RikkaHub's stateless Provider and TextGenerationParams:
https://github.com/rikkahub/rikkahub/blob/master/ai/src/main/java/me/rerere/ai/provider/Provider.kt

Model families describe model capabilities. Endpoint adapters describe
the wire parameters and transport the hosting service actually accepts.
"""
from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Any, Mapping
from urllib.parse import urlsplit


@dataclass(frozen=True)
class EndpointPolicy:
    name: str
    json_streaming: bool = True
    include_stream_usage: bool = False
    token_parameter: str | None = None


def resolve(provider: Mapping[str, Any]) -> EndpointPolicy:
    host = (urlsplit(str(provider.get("base_url") or "")).hostname or "").lower()
    model = str(provider.get("model") or "").lower()
    if host.endswith(".maas.aliyuncs.com"):
        return EndpointPolicy("aliyun_maas", include_stream_usage=True, token_parameter="max_tokens")
    if host in {"api.siliconflow.cn", "api.siliconflow.com"}:
        return EndpointPolicy("siliconflow", token_parameter="max_tokens")
    if host in {"api.deepseek.com", "api.openai.com", "api.anthropic.com",
                "dashscope.aliyuncs.com", "api.moonshot.cn", "open.bigmodel.cn"}:
        return EndpointPolicy("official", include_stream_usage=host == "api.deepseek.com")
    if host and (provider.get("kind") == "custom" or host in {"buji.cc", "www.buji.cc"}):
        # A complete response avoids truncated JSON SSE on DeepSeek relays.
        # Keep streaming on other families; some relays limit non-stream duration.
        # Kimi K3 relays may send reasoning deltas without a text delta in
        # structured streams. Use the complete response path for JSON calls.
        return EndpointPolicy(
            "relay",
            json_streaming=("deepseek" not in model and "kimi-k3" not in model),
        )
    return EndpointPolicy("generic")


def reasoning_fields(
    provider: Mapping[str, Any], family: str, effort: str | None
) -> dict[str, Any]:
    """Translate reasoning intent to the endpoint's own wire protocol."""
    if not effort:
        return {}
    endpoint = resolve(provider)
    model = str(provider.get("model") or "").lower()
    if endpoint.name == "aliyun_maas" and supports_maas_thinking_switch(model):
        return {"enable_thinking": effort != "none"}
    if endpoint.name == "siliconflow":
        # https://docs.siliconflow.cn/docs/api/chat-completions-post
        if family == "deepseek" and "v4" in model:
            if effort == "none":
                return {"enable_thinking": False}
            return {"enable_thinking": True,
                    "reasoning_effort": "max" if effort in {"xhigh", "max"} else "high"}
        if family == "qwen" and "qwen3" in model:
            return {"enable_thinking": effort != "none"}
        # Always-reasoning models may not implement a switch.
        return {}
    if family == "deepseek" and effort == "none":
        return {"thinking": {"type": "disabled"}}
    if effort == "none":
        return {}
    return {"reasoning_effort": effort}


def supports_maas_thinking_switch(model: str) -> bool:
    # Only use this override on models verified to accept false. Some
    # hosted variants require thinking and reject an explicit false with 400.
    return model.lower() in {"qwen3.5-flash", "deepseek-v4.1-flash", "kimi-k2.5", "glm-5"}


def json_mode_rejected(exc: Exception) -> bool:
    """Only retry a request which the API explicitly rejected before generation."""
    status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
    if status not in {400, 422}:
        return False
    message = str(exc).lower()
    return bool(re.search(r"response[_ .-]?format|json[_ .-]?object", message)) and any(
        word in message for word in ("unsupported", "not support", "not allowed", "unknown",
                                     "unexpected", "invalid", "unrecognized", "不支持")
    )
