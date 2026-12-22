"""模型调用策略、模型家族匹配和真实能力探测。

这个模块只负责“应该怎样调用模型”，不负责发送 HTTP 请求。具体协议的传输仍由
``llm.py`` 负责，避免把供应商特例散落在课程、聊天和设置路由中。

策略优先级如下：

1. 调用方显式传入的字段
2. 已缓存的真实探测结果
3. 可靠的模型家族预设
4. 通用安全默认值

探测缓存只保存接口地址、协议、模型和能力结果，不保存 API Key，也不会把一次
鉴权失败或网络超时误判成“模型不支持”。
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import threading
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from . import provider_adapters

REASONING_OFF_VALUES = frozenset(
    {"off", "disabled", "disable", "none", "false", "no", "0", "关闭", "禁用", "停用"}
)
REASONING_ON_VALUES = frozenset(
    {"on", "enabled", "enable", "true", "yes", "1", "default", "auto", "开启", "启用", "默认"}
)
OPENAI_EFFORT_VALUES = ("none", "minimal", "low", "medium", "high", "xhigh", "max")
DEFAULT_REASONING_EFFORT = "medium"
ANTHROPIC_THINKING_BUDGETS = {"low": 2048, "medium": 8192, "high": 24576}
ANTHROPIC_THINKING_HEADROOM = 4096

_CACHE_LOCK = threading.RLock()
_CACHE_MEMORY: dict[str, dict[str, Any]] | None = None
_CACHE_PATH: Path | None = None
_CACHE_TTL_SECONDS = float(os.getenv("LORE_MODEL_PROFILE_TTL", "2592000") or 2592000)


@dataclass(frozen=True)
class ModelFamilyPreset:
    key: str
    aliases: tuple[str, ...]
    display_name: str
    default_api_format: str
    default_context_window: int | None
    default_max_output_tokens: int | None
    reasoning_variants: tuple[str, ...] = ()
    supports_reasoning: bool = False
    supports_json_mode: bool = True
    supports_tools: bool = True
    reasoning_transport: str = "openai_extra_body"
    output_token_parameter: str = "max_tokens"
    extra_body_defaults: dict[str, Any] = field(default_factory=dict)


MODEL_FAMILY_PRESETS: tuple[ModelFamilyPreset, ...] = (
    ModelFamilyPreset(
        key="gpt",
        aliases=("gpt", "openai", "o1", "o3", "o4"),
        display_name="GPT / OpenAI",
        default_api_format="openai_chat",
        default_context_window=128000,
        default_max_output_tokens=16384,
        reasoning_variants=("minimal", "low", "medium", "high", "xhigh", "max"),
        supports_reasoning=True,
        reasoning_transport="openai_reasoning_effort",
        output_token_parameter="max_completion_tokens",
    ),
    ModelFamilyPreset(
        key="claude",
        aliases=("claude", "anthropic"),
        display_name="Claude / Anthropic",
        default_api_format="anthropic",
        default_context_window=200000,
        default_max_output_tokens=8192,
        reasoning_variants=("low", "medium", "high"),
        supports_reasoning=True,
        reasoning_transport="anthropic_thinking",
        output_token_parameter="max_tokens",
    ),
    ModelFamilyPreset(
        key="qwen",
        aliases=("qwen", "qwq", "tongyi", "dashscope"),
        display_name="Qwen / 通义千问",
        default_api_format="openai_chat",
        default_context_window=131072,
        default_max_output_tokens=8192,
        reasoning_variants=("low", "medium", "high"),
        supports_reasoning=True,
        reasoning_transport="openai_reasoning_effort",
    ),
    ModelFamilyPreset(
        key="kimi",
        aliases=("kimi", "moonshot"),
        display_name="Kimi / Moonshot",
        default_api_format="openai_chat",
        default_context_window=131072,
        default_max_output_tokens=8192,
        supports_reasoning=False,
        reasoning_transport="openai_reasoning_effort",
    ),
    ModelFamilyPreset(
        key="deepseek",
        aliases=("deepseek",),
        display_name="DeepSeek",
        default_api_format="openai_chat",
        default_context_window=131072,
        default_max_output_tokens=8192,
        reasoning_variants=("low", "medium", "high"),
        supports_reasoning=True,
        reasoning_transport="deepseek_thinking",
        extra_body_defaults={"thinking": {"type": "enabled"}},
    ),
    ModelFamilyPreset(
        key="glm",
        aliases=("glm", "chatglm", "zhipu", "z.ai", "zai"),
        display_name="GLM / 智谱",
        default_api_format="openai_chat",
        default_context_window=131072,
        default_max_output_tokens=8192,
        reasoning_variants=("low", "medium", "high"),
        supports_reasoning=True,
        reasoning_transport="openai_reasoning_effort",
    ),
    ModelFamilyPreset(
        key="generic",
        aliases=(),
        display_name="兼容 OpenAI 的模型",
        default_api_format="openai_chat",
        default_context_window=None,
        default_max_output_tokens=None,
        supports_reasoning=False,
        supports_json_mode=True,
        supports_tools=True,
    ),
)


@dataclass(frozen=True)
class ReasoningRequest:
    enabled: bool
    effort: str | None = None


@dataclass(frozen=True)
class ResolvedModelProfile:
    family: str
    display_name: str
    source: str
    matched_by: str
    api_format: str
    context_window: int | None
    max_output_tokens: int | None
    reasoning_variants: tuple[str, ...]
    supports_reasoning: bool
    supports_json_mode: bool
    supports_tools: bool
    reasoning_transport: str
    output_token_parameter: str
    extra_body_defaults: dict[str, Any] = field(default_factory=dict)
    probed_at: float | None = None
    field_sources: dict[str, str] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["reasoning_variants"] = list(self.reasoning_variants)
        return value


def normalize_model_name(model: Any) -> str:
    return str(model or "").strip().lower()


def _short_model_name(model: Any) -> str:
    return normalize_model_name(model).rsplit("/", 1)[-1]


def _preset_for_family(key: str) -> ModelFamilyPreset:
    return next(item for item in MODEL_FAMILY_PRESETS if item.key == key)


def match_model_family(model: Any, base_url: str = "") -> tuple[ModelFamilyPreset, str]:
    """根据完整模型 ID 和接口地址匹配家族。

    优先检查完整 ID，随后检查供应商域名。这样 ``deepseek-ai/DeepSeek-V4.1-Flash``
    和自定义代理暴露的 ``DeepSeek-V4.1-Flash`` 都会得到同一套策略。
    """
    name = normalize_model_name(model)
    # A gateway namespace may be a model vendor itself (openai/qwen3).
    for segment in reversed(name.split("/")):
        for preset in MODEL_FAMILY_PRESETS:
            for alias in preset.aliases:
                suffix = r"(?![a-z0-9])" if alias in {"o1", "o3", "o4"} else r"(?![a-z])"
                if re.search(r"(?<![a-z0-9])" + re.escape(alias) + suffix, segment):
                    return preset, "model_name"
    host = (urlsplit(str(base_url or "")).hostname or "").lower()
    host_aliases = {
        "api.openai.com": "gpt",
        "api.anthropic.com": "claude",
        "api.deepseek.com": "deepseek",
        "api.moonshot.cn": "kimi",
        "dashscope.aliyuncs.com": "qwen",
        "open.bigmodel.cn": "glm",
    }
    for domain, key in host_aliases.items():
        if host == domain or host.endswith("." + domain):
            return _preset_for_family(key), "base_url"
    return _preset_for_family("generic"), "fallback"


def _profile_cache_path() -> Path:
    data_dir = Path(os.getenv("LORE_DATA_DIR") or (Path(__file__).resolve().parent.parent / "data"))
    return data_dir / "model_profiles.json"


def profile_cache_key(provider: dict[str, Any]) -> str:
    raw = "\n".join(
        (
            str(provider.get("base_url") or "").strip().rstrip("/").lower(),
            str(provider.get("api_format") or "openai_chat").strip().lower(),
            str(provider.get("model") or "").strip(),
            # Scope authenticated observations to the credential that produced
            # them. Only the resulting digest is persisted.
            hashlib.sha256(str(provider.get("api_key") or "").encode("utf-8")).hexdigest(),
        )
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _read_cache() -> dict[str, dict[str, Any]]:
    global _CACHE_MEMORY, _CACHE_PATH
    with _CACHE_LOCK:
        path = _profile_cache_path()
        if _CACHE_MEMORY is not None and path == _CACHE_PATH:
            return _CACHE_MEMORY
        try:
            body = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            body = {}
        _CACHE_PATH = path
        _CACHE_MEMORY = {
            str(key): value
            for key, value in (body.items() if isinstance(body, dict) else ())
            if isinstance(key, str) and isinstance(value, dict)
        }
        return _CACHE_MEMORY


def _write_cache(cache: dict[str, dict[str, Any]]) -> None:
    global _CACHE_MEMORY
    with _CACHE_LOCK:
        path = _profile_cache_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(cache, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
        _CACHE_MEMORY = copy.deepcopy(cache)


def clear_profile_cache() -> None:
    global _CACHE_MEMORY
    with _CACHE_LOCK:
        _CACHE_MEMORY = None


def get_cached_profile(provider: dict[str, Any]) -> dict[str, Any] | None:
    item = _read_cache().get(profile_cache_key(provider))
    if not item or item.get("version") != 2:
        return None
    probed_at = item.get("probed_at")
    if not isinstance(probed_at, (int, float)) or (_CACHE_TTL_SECONDS > 0 and time.time() - probed_at > _CACHE_TTL_SECONDS):
        return None
    return copy.deepcopy(item)


def _settings(provider: dict[str, Any], key: str) -> dict[str, Any]:
    value = provider.get(key)
    return value if isinstance(value, dict) else {}


def _profile_from_preset(provider: dict[str, Any]) -> ResolvedModelProfile:
    preset, matched_by = match_model_family(provider.get("model"), provider.get("base_url", ""))
    configured_reasoning = _settings(provider, "reasoning")
    configured_capabilities = _settings(provider, "capabilities")
    variants = (
        tuple(str(item) for item in configured_reasoning.get("variants") or ())
        if isinstance(configured_reasoning.get("variants"), list) and configured_reasoning["variants"]
        else preset.reasoning_variants
    )
    return ResolvedModelProfile(
        family=preset.key,
        display_name=preset.display_name,
        source="preset",
        matched_by=matched_by,
        api_format=str(provider.get("api_format") or preset.default_api_format),
        context_window=_positive_int(
            provider.get("context_window"), preset.default_context_window
        ),
        max_output_tokens=_positive_int(
            provider.get("max_output_tokens"), preset.default_max_output_tokens
        ),
        reasoning_variants=variants,
        supports_reasoning=(
            bool(configured_reasoning.get("enabled"))
            if isinstance(configured_reasoning.get("enabled"), bool)
            else preset.supports_reasoning
        ),
        # JSON object mode and native JSON Schema are different capabilities.
        supports_json_mode=preset.supports_json_mode,
        supports_tools=(
            bool(configured_capabilities.get("tool_call"))
            if isinstance(configured_capabilities.get("tool_call"), bool)
            else preset.supports_tools
        ),
        reasoning_transport=preset.reasoning_transport,
        output_token_parameter=provider_adapters.resolve(provider).token_parameter or preset.output_token_parameter,
        extra_body_defaults=copy.deepcopy(preset.extra_body_defaults),
    )


def resolve_model_profile(provider: dict[str, Any]) -> ResolvedModelProfile:
    """合并显式配置、真实探测结果和模型家族预设。"""
    base = _profile_from_preset(provider)
    cached = get_cached_profile(provider) or {}
    caps = _settings(provider, "capabilities")
    reasoning = _settings(provider, "reasoning")
    explicit = {
        "supports_reasoning": isinstance(reasoning.get("enabled"), bool),
        "supports_json_mode": False,
        "supports_tools": isinstance(caps.get("tool_call"), bool),
        "context_window": bool(_positive_int(provider.get("context_window"), None)),
        "max_output_tokens": bool(_positive_int(provider.get("max_output_tokens"), None)),
    }
    sources = {}
    changes = {}
    for key, configured in explicit.items():
        if configured:
            sources[key] = "configured"
        elif key.startswith("supports_") and isinstance(cached.get(key), bool):
            changes[key] = cached[key]
            sources[key] = "probe"
        else:
            sources[key] = "unknown" if base.family == "generic" else "preset"
    if changes.get("supports_reasoning") and cached.get("reasoning_transport") == "openai_reasoning_effort":
        changes["reasoning_transport"] = cached["reasoning_transport"]
        if not base.reasoning_variants:
            changes["reasoning_variants"] = ("low",)
    return replace(base, **changes, field_sources=sources, source="probe" if changes else "preset",
                   probed_at=cached.get("probed_at"))


def _positive_int(value: Any, fallback: int | None) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return fallback


def reasoning_request(provider: dict[str, Any]) -> ReasoningRequest:
    reasoning = provider.get("reasoning")
    if not isinstance(reasoning, dict) or reasoning.get("enabled") is not True:
        return ReasoningRequest(False)
    variants = reasoning.get("variants")
    if not isinstance(variants, list) or not variants:
        return ReasoningRequest(False)
    variant = str(provider.get("reasoning_variant") or "").strip() or str(
        reasoning.get("default_variant") or ""
    ).strip()
    if not variant:
        return ReasoningRequest(False)
    lowered = variant.lower()
    if lowered in REASONING_OFF_VALUES:
        return ReasoningRequest(False)
    if lowered in REASONING_ON_VALUES:
        return ReasoningRequest(True, None)
    return ReasoningRequest(True, lowered)


def openai_reasoning_effort(provider: dict[str, Any]) -> str | None:
    request = reasoning_request(provider)
    if not request.enabled:
        return None
    forced = provider.get("_probe_reasoning_effort")
    effort = str(forced or request.effort or DEFAULT_REASONING_EFFORT).strip().lower()
    if effort == "none":
        return None
    return effort


def chat_options(provider: dict[str, Any], limit: int | None) -> dict[str, Any]:
    """Chat Completions 的三种调用路径共享同一份参数翻译。"""
    profile = provider.get("_model_profile") or resolve_model_profile(provider).as_dict()
    options = {}
    if limit is not None:
        options[profile["output_token_parameter"]] = limit
    effort = openai_reasoning_effort(provider) or provider.get("_course_effort")
    reasoning = _settings(provider, "reasoning")
    variant = provider.get("reasoning_variant") or reasoning.get("default_variant")
    if variant is not None and str(variant).strip().lower() in REASONING_OFF_VALUES:
        effort = "none"
    extra = provider_adapters.reasoning_fields(provider, profile["family"], effort)
    if extra:
        options["extra_body"] = extra
        if provider.get("_gateway_effort_off") and "thinking" in extra:
            options["extra_body"]["reasoning_effort"] = "none"
    return options


def course_provider(provider: dict[str, Any], route: str) -> dict[str, Any]:
    """给课程任务套用轻量、可解释的模型策略。显式推理选择永远优先。"""
    selected = dict(provider)
    profile = resolve_model_profile(provider)
    selected["_model_profile"] = profile.as_dict()
    selected["model_family"] = profile.family
    # Custom DeepSeek relays frequently emit reasoning deltas but omit the
    # final streaming finish marker for JSON requests. Their complete
    # non-stream response is still valid, so prefer that transport up front.
    # Official endpoints keep the lower-latency streaming path.
    endpoint = provider_adapters.resolve(provider)
    selected.setdefault("_structured_streaming", endpoint.json_streaming)
    if (endpoint.name == "aliyun_maas" and provider_adapters.supports_maas_thinking_switch(
            str(provider.get("model") or "")) and not provider.get("reasoning_variant")
            and not _settings(provider, "reasoning").get("default_variant")):
        selected["_course_effort"] = "none"
        return selected
    if endpoint.name == "relay" and profile.family == "deepseek":
        # Some relays ignore thinking-off fields but still return a complete
        # non-stream response. Preserve the answer and let schema/quality
        # gates judge it instead of replaying the whole request.
        selected["_allow_unexpected_reasoning_with_text"] = True
    if profile.family != "deepseek" or provider.get("api_format", "openai_chat") != "openai_chat":
        return selected
    reasoning = provider.get("reasoning")
    model_name = _short_model_name(provider.get("model"))
    is_flash = model_name in {"deepseek-flash", "deepseek-v4.1-flash"} or "flash" in model_name
    if (
        not is_flash
        or provider.get("reasoning_variant")
        or (isinstance(reasoning, dict) and reasoning.get("enabled") and reasoning.get("default_variant"))
    ):
        return selected
    if route in {"plan", "roadmap", "stage_lessons", "contract", "project", "discipline", "teaching", "explain", "example", "activities", "review",
                 "reverse_assess", "reverse_outline", "reverse_review",
                 "course_blueprint", "course_stage", "course_section", "course_review",
                 "produce_content", "produce_quiz", "dispatch"}:
        selected["_course_effort"] = "none"
    return selected


def probe_result(
    provider: dict[str, Any],
    *,
    supports_json_mode: bool,
    supports_reasoning: bool | None,
    supports_tools: bool | None = None,
    reasoning_transport: str | None = None,
) -> dict[str, Any]:
    """构造可持久化的探测结果。未被探测的能力保持 None，避免误判。"""
    result = {"version": 2, "probed_at": time.time(), "supports_json_mode": supports_json_mode}
    if supports_reasoning is not None:
        result["supports_reasoning"] = bool(supports_reasoning)
    if supports_tools is not None:
        result["supports_tools"] = bool(supports_tools)
    if reasoning_transport:
        result["reasoning_transport"] = reasoning_transport
    return result


def remember_json_mode(provider: dict[str, Any], supported: bool) -> None:
    """Persist a verified compatibility observation for this exact endpoint/model/key."""
    with _CACHE_LOCK:
        cache = _read_cache().copy()
        existing = get_cached_profile(provider) or {}
        cache[profile_cache_key(provider)] = {
            **existing, "version": 2, "probed_at": time.time(), "supports_json_mode": supported,
        }
        _write_cache(cache)


async def probe_model(
    provider: dict[str, Any],
    call: Callable[..., Awaitable[str]],
    *,
    force: bool = False,
) -> dict[str, Any]:
    """用最多两次极小真实调用探测未知模型，并缓存结果。

    第一次调用验证基础协议和 JSON 模式。第二次只对未知模型尝试低档推理参数。
    任何鉴权、限流、网络或超时错误都会直接返回失败信息，不会写入“能力不支持”。
    """
    cached = None if force else get_cached_profile(provider)
    if cached:
        return {"ok": True, "cached": True, "profile": resolve_model_profile(provider).as_dict()}

    preset, _ = match_model_family(provider.get("model"), provider.get("base_url", ""))
    probe_provider = {
        **provider,
        "max_output_tokens": 32,
        "_probe": True,
        "_force_json_mode": True,
        "_structured_streaming": False,
    }
    if preset.key == "deepseek":
        probe_provider["_course_effort"] = "none"
    messages = [{"role": "user", "content": '只回复 JSON：{"ok":true}'}]
    try:
        response = await call(
            probe_provider,
            messages,
            json_mode=True,
            max_seconds=12,
            max_attempts=1,
        )
        try:
            parsed = json.loads(response)
        except (ValueError, TypeError):
            parsed = None
        valid_json = isinstance(parsed, dict) and parsed.get("ok") is True
        supports_json = valid_json and not probe_provider.get("_json_mode_fallback")
    except Exception as exc:  # noqa: BLE001 - 探测必须把具体错误交给设置页
        return {
            "ok": False,
            "cached": False,
            "error_type": type(exc).__name__,
            "error": _probe_error(provider, exc),
        }
    if not valid_json:
        # A non-empty response is insufficient evidence that JSON mode works.
        # Do not persist a negative probe as a successful capability profile.
        return {
            "ok": False,
            "cached": False,
            "error_type": "InvalidStructuredOutput",
            "error": "模型未返回可解析的 {\"ok\":true} JSON",
        }

    supports_reasoning: bool | None = None
    reasoning_transport: str | None = None
    if preset.key == "generic" and provider.get("api_format", "openai_chat") == "openai_chat":
        observations = {}
        reasoning_provider = {
            **probe_provider,
            "_probe_observations": observations,
            "_force_json_mode": False,
            "_prompt_json_only": not supports_json,
            "reasoning": {"enabled": True, "variants": ["low"], "default_variant": "low"},
            "reasoning_variant": "low",
            "_probe_reasoning_effort": "low",
        }
        try:
            await call(
                reasoning_provider,
                messages,
                json_mode=True,
                max_seconds=12,
                max_attempts=1,
            )
        except Exception as exc:  # noqa: BLE001
            status = getattr(exc, "status_code", None) or getattr(exc, "status", None)
            if status in (400, 422) and re.search(r"reasoning[_ .-]?effort", str(exc), re.I):
                supports_reasoning = False
            else:
                return {"ok": False, "cached": False, "error_type": type(exc).__name__,
                        "error": _probe_error(provider, exc)}
        else:
            if observations.get("reasoning_chunks", 0) > 0:
                supports_reasoning = True
                reasoning_transport = "openai_reasoning_effort"

    result = probe_result(
        provider,
        supports_json_mode=supports_json,
        supports_reasoning=supports_reasoning,
        reasoning_transport=reasoning_transport,
    )
    with _CACHE_LOCK:
        cache = _read_cache().copy()
        cache[profile_cache_key(provider)] = result
        _write_cache(cache)
    return {"ok": True, "cached": False, "profile": resolve_model_profile(provider).as_dict()}


def _probe_error(provider, exc):
    key = provider.get("api_key")
    return (str(exc).replace(key, "***") if key else str(exc))[:500]
