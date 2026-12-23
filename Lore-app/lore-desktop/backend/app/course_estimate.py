"""Pre-generation cost/time forecast derived from the same contract the engine uses.

The forecast is intentionally conservative and transparent: it reports ranges
and the assumptions behind them (outline review, per-lesson generation, number
of lessons), and never pretends to know a provider bill before it happens.
"""
from __future__ import annotations

from typing import Any

from . import costing
from .course_facts import LearningContract
from .course_planning import PlanningStrategy, lesson_scope_units


# Token/request assumptions come from measured production runs (v2 and v3):
# the reverse outline stage is roughly five model calls, and each lesson
# (activities, explanation, example/lab, independent review) is roughly
# twelve calls with ~95k prompt and ~5k completion tokens.
OUTLINE_REQUESTS = 5
OUTLINE_PROMPT_TOKENS = 90_000
OUTLINE_COMPLETION_TOKENS = 16_000
LESSON_REQUESTS = 12
LESSON_PROMPT_TOKENS = 95_000
LESSON_COMPLETION_TOKENS = 5_000


def estimate_course(intent, contract: LearningContract, *, model: str = "") -> dict[str, Any]:
    strategy = PlanningStrategy.select(intent, contract)
    lessons = strategy.lesson_count(len(contract.must_have), lesson_scope_units(contract.must_have))
    all_lessons = bool(getattr(intent, "all_lessons", False))
    generated = lessons if all_lessons else 1
    requests = OUTLINE_REQUESTS + generated * LESSON_REQUESTS + (0 if getattr(intent, "contract", None) else 2)
    prompt_tokens = OUTLINE_PROMPT_TOKENS + generated * LESSON_PROMPT_TOKENS
    completion_tokens = OUTLINE_COMPLETION_TOKENS + generated * LESSON_COMPLETION_TOKENS
    price = costing.price_for(model or "")
    cost = price.estimate(prompt_tokens, completion_tokens) if price else None
    # Time: outline includes search/fetch and independent review rounds; each
    # lesson is generated sequentially with its own review and possible repair.
    outline_seconds = 150 + (12 if getattr(intent, "web_search", False) else 0)
    low_seconds = outline_seconds + generated * 25
    high_seconds = outline_seconds * 2 + generated * 75
    return {
        "ready": True,
        "lesson_count": lessons,
        "lessons_generated": generated,
        "all_lessons": all_lessons,
        "web_search": bool(getattr(intent, "web_search", False)),
        "model": model,
        "requests": requests,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "pricing_status": "estimated" if cost is not None else "token_only",
        "currency": price.currency if price else None,
        "cost_usd_low": round(cost * 0.65, 4) if cost is not None else None,
        "cost_usd_high": round(cost * 1.5, 4) if cost is not None else None,
        "cost_usd_expected": round(cost, 4) if cost is not None else None,
        "duration_seconds_low": low_seconds,
        "duration_seconds_high": high_seconds,
        "assumptions": [
            f"按 {lessons} 个节点估算，本次生成 {generated} 个节点；同一次任务的缓存命中可能降低实际费用。",
            "课时按每课约 12 次模型调用、9.5 万输入 token、0.5 万输出 token 估算。",
            "费用按当前模型公开价格估算；未配置价格的模型只显示 token 估算。",
            "真实耗时受模型速度、联网检索与独立审校修订轮数影响。",
        ],
    }


def estimate_for_row(row) -> dict[str, Any] | None:
    """Estimate for a persisted course job (used for progress-page transparency)."""
    if not row["contract"] or row["node_id"]:
        return None
    try:
        from .course_facts import LearningContract
        import json
        from types import SimpleNamespace

        contract = LearningContract.model_validate_json(row["contract"])
        intent = SimpleNamespace(
            goal=row["goal"], level=row["level"], web_search=bool(row["web_search"]),
            depth=row["depth"] or "自动", contract=contract, budget_usd=row["budget_usd"],
            all_lessons=bool(row["all_lessons"]),
        )
        model_ref = json.loads(row["retry_model_ref"] or row["model_ref"] or "{}") if (row["retry_model_ref"] or row["model_ref"]) else {}
        return estimate_course(intent, contract, model=str(model_ref.get("model") or ""))
    except Exception:
        return None
