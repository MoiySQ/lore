"""统一的模型生成策略模块。

这个模块把“调用哪个模型、使用多少输出预算、允许多长时间、是否启用推理”
从课程编排和角色派工中抽离出来。它不拥有课程状态，也不负责把回复解释成
领域对象。这样课程运行时只负责缓存、schema 和事实校验，聊天与角色派工也能
复用同一套供应商策略。

策略分三层：

* ``model_runtime`` 负责模型家族、协议能力和真实探测结果。
* 本模块负责按角色分配成本、超时和重试策略。
* ``llm`` 只负责具体协议的请求与响应解析。
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, NamedTuple

from . import course_model_router, llm, model_runtime


@dataclass(frozen=True)
class GenerationPolicy:
    """一个生成角色的稳定调用预算。"""

    role: str
    max_output_tokens: int | None
    timeout_seconds: float
    max_attempts: int
    retry_connect_only: bool = False
    reasoning: str = "inherit"


ROLE_POLICIES: dict[str, GenerationPolicy] = {
    # These are upper bounds for runaway output. They leave room for the
    # complete JSON object while preventing a provider default from silently
    # allocating a very large completion budget for a small object.
    "interview": GenerationPolicy("interview", 1400, 60, 1),
    "contract": GenerationPolicy("contract", 2800, 300, 1),
    "project": GenerationPolicy("project", 3200, 300, 1),
    "discipline": GenerationPolicy("discipline", 2800, 300, 1),
    "teaching": GenerationPolicy("teaching", 2600, 300, 1),
    "plan": GenerationPolicy("plan", 12000, 420, 1),
    "roadmap": GenerationPolicy("roadmap", 6000, 300, 1),
    "stage_lessons": GenerationPolicy("stage_lessons", 4800, 240, 1),
    # The reverse roles return dense Chinese JSON after the model's own
    # reasoning; a 4k cap was consumed entirely by reasoning and produced an
    # empty answer. Keep enough headroom for reasoning plus the final object.
    "reverse_assess": GenerationPolicy("reverse_assess", 9000, 300, 1),
    "reverse_outline": GenerationPolicy("reverse_outline", 24000, 480, 1),
    "reverse_review": GenerationPolicy("reverse_review", 18000, 300, 1),
    "generate": GenerationPolicy("generate", 16000, 420, 1),
    "activities": GenerationPolicy("activities", 5200, 300, 1),
    "explain": GenerationPolicy("explain", 4800, 300, 1),
    "example": GenerationPolicy("example", 4800, 300, 1),
    # Review is the final quality gate. Its caller owns one transport retry so
    # a gateway 5xx cannot be multiplied by a second retry loop in llm.chat_once.
    "review": GenerationPolicy("review", 3600, 300, 1),
    "memory": GenerationPolicy("memory", 1400, 90, 1),
    "grading": GenerationPolicy("grading", 1800, 120, 1),
    "assessment": GenerationPolicy("assessment", 2600, 180, 1),
    "summary": GenerationPolicy("summary", 2600, 180, 1),
    "dispatch": GenerationPolicy("dispatch", 8000, 300, 1, True),
    "course_blueprint": GenerationPolicy("course_blueprint", 16000, 420, 1, True),
    "course_stage": GenerationPolicy("course_stage", 12000, 420, 1, True),
    "course_section": GenerationPolicy("course_section", 6000, 300, 1, True),
    "course_review": GenerationPolicy("course_review", 3600, 300, 1, True),
    "produce_content": GenerationPolicy("produce_content", 6000, 300, 1, True),
    "produce_quiz": GenerationPolicy("produce_quiz", 7000, 420, 1, True),
}

DEFAULT_POLICY = GenerationPolicy("default", 4000, 300, 1)


def _lesson_count(output_hint: Any) -> int | None:
    if isinstance(output_hint, int) and output_hint > 0:
        return output_hint
    if not isinstance(output_hint, dict):
        return None
    contract = output_hint.get("contract")
    if isinstance(contract, dict):
        value = contract.get("lessons")
    else:
        value = getattr(contract, "lessons", None)
    return value if isinstance(value, int) and value > 0 else None


def policy_for(
    role: str,
    *,
    max_seconds: float | None = None,
    output_hint: Any = None,
) -> GenerationPolicy:
    """返回角色策略，可用调用方墙钟预算收紧超时。"""

    policy = ROLE_POLICIES.get(role, DEFAULT_POLICY)
    timeout = policy.timeout_seconds
    if max_seconds is not None and max_seconds > 0:
        timeout = min(timeout, float(max_seconds))
    output_tokens = policy.max_output_tokens
    if role in {"plan", "reverse_outline"}:
        # A 120-lesson plan is materially larger than a short plan. Scale the
        # cap with the requested lesson count, while keeping a hard ceiling.
        count = _lesson_count(output_hint) or 8
        if count <= 12:
            # Short plans should not receive a long-course output budget. A
            # smaller cap also limits repeated malformed arrays during repair.
            output_tokens = min(6000, max(3500, 1200 + count * 450))
        else:
            output_tokens = min(24000, max(8000, 1800 + count * 180))
        if role == "reverse_outline":
            # A reverse outline carries demonstration, practice, evidence and
            # recovery descriptions per lesson, so it needs a wider cap.
            # Reasoning tokens share this budget; short courses still need a
            # floor that leaves room for reasoning before any JSON text.
            output_tokens = min(30000, max(output_tokens, 12000 + count * 400))
    if role == "reverse_review":
        # Reviewing a long outline means reading every lesson description
        # before emitting findings; the reasoning stream alone consumed an
        # 8k and then a 12k budget on a three-lesson course in real runs before
        # succeeding at 18k. Scale the cap with lesson count while keeping the
        # same ceiling as the outline.
        count = _lesson_count(output_hint) or 8
        output_tokens = min(24000, max(18000, 9000 + count * 300))
    return GenerationPolicy(
        role=policy.role,
        max_output_tokens=output_tokens,
        timeout_seconds=timeout,
        max_attempts=policy.max_attempts,
        retry_connect_only=policy.retry_connect_only,
        reasoning=policy.reasoning,
    )


class PreparedCall(NamedTuple):
    provider: dict[str, Any]
    policy: GenerationPolicy

    async def execute(self, messages, *, json_mode: bool, fixture_kind=None, remaining=None) -> str:
        timeout = self.policy.timeout_seconds
        if remaining is not None:
            if remaining <= 0:
                raise llm.LLMDeadlineExceeded("模型请求已超时")
            timeout = min(timeout, remaining)
        return await llm.chat_once(
            self.provider, messages, json_mode=json_mode, fixture_kind=fixture_kind,
            max_seconds=timeout, max_attempts=self.policy.max_attempts,
            retry_connect_only=self.policy.retry_connect_only,
        )

def prepare_provider(
    provider: dict[str, Any],
    role: str,
    *,
    max_seconds: float | None = None,
    output_hint: Any = None,
) -> PreparedCall:
    """应用统一的模型家族策略和角色预算。

    已有显式 ``max_output_tokens`` 只能把上限调小，不能越过角色安全上限。
    ``reasoning_variant`` 等用户显式设置继续由 ``model_runtime`` 保留。
    """

    selected = course_model_router.prepare(
        model_runtime.course_provider(dict(provider), role),
        role,
        lesson_count=_lesson_count(output_hint),
    )
    policy = policy_for(role, max_seconds=max_seconds, output_hint=output_hint)
    configured = selected.get("max_output_tokens")
    if isinstance(configured, int) and not isinstance(configured, bool) and configured > 0:
        selected["max_output_tokens"] = (
            min(configured, policy.max_output_tokens)
            if policy.max_output_tokens
            else configured
        )
    elif policy.max_output_tokens:
        selected["max_output_tokens"] = policy.max_output_tokens

    selected["_generation_role"] = role
    # A gateway can accept "disabled" and still emit thousands of hidden
    # tokens. Bound unexpected reasoning separately from legitimate text.
    options = model_runtime.chat_options(selected, None).get("extra_body", {})
    if (
        not selected.get("_allow_unexpected_reasoning_with_text")
        and (
            options.get("thinking", {}).get("type") == "disabled"
            or options.get("enable_thinking") is False
        )
    ):
        selected["_unexpected_reasoning_chars"] = min(
            2048 if role == "review" else 4096, selected["max_output_tokens"] * 2
        )
    selected["_generation_policy"] = {
        "max_output_tokens": policy.max_output_tokens,
        "timeout_seconds": policy.timeout_seconds,
        "max_attempts": policy.max_attempts,
        "retry_connect_only": policy.retry_connect_only,
        "route": selected.get("_course_route", "balanced"),
        "route_reason": selected.get("_route_reason", "balanced_default"),
    }
    return PreparedCall(selected, policy)


async def generate_text(provider, messages, *, role: str, fixture_kind: str | None = None) -> str:
    return await prepare_provider(provider, role).execute(messages, json_mode=False, fixture_kind=fixture_kind)


async def generate_json(
    provider: dict[str, Any],
    messages: list[dict[str, Any]],
    role: str,
    *,
    max_seconds: float | None = None,
    fixture_kind: str | None = None,
    output_hint: Any = None,
) -> str:
    """执行一次统一的 JSON 生成请求。

    重试归属由本模块明确决定，底层 SDK 不再自行叠加重试。结构化结果的
    schema 校验和修复仍由调用方处理，因为不同领域对象的修复规则不同。
    """

    request = prepare_provider(
        provider, role, max_seconds=max_seconds, output_hint=output_hint
    )
    return await request.execute(messages, json_mode=True, fixture_kind=fixture_kind)


def policy_snapshot(provider: dict[str, Any], role: str) -> dict[str, Any]:
    """返回 UI、观测和测试可用的策略快照。"""

    selected, policy = prepare_provider(provider, role)
    profile = selected.get("_model_profile") or model_runtime.resolve_model_profile(selected).as_dict()
    return {
        "role": role,
        "family": profile.get("family"),
        "source": profile.get("source"),
        "api_format": selected.get("api_format", "openai_chat"),
        "model": selected.get("model"),
        "max_output_tokens": selected.get("max_output_tokens"),
        "timeout_seconds": policy.timeout_seconds,
        "max_attempts": policy.max_attempts,
        "retry_connect_only": policy.retry_connect_only,
        "reasoning": selected.get("_course_effort") or selected.get("reasoning_variant") or "inherit",
    }
