"""Deterministic model routing for course generation.

The router keeps selection explainable and cheap. A user-selected provider
remains the primary choice. The route only changes generation presets and
exposes fallback candidates supplied by settings or the caller.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Any, Iterable


FAST_ROLES = {
    "interview", "contract", "discipline", "teaching", "explain", "example",
    "activities", "lab_files", "produce_content", "produce_quiz", "summary", "grading",
}
DEEP_ROLES = {
    "plan", "roadmap", "stage_lessons", "review", "course_blueprint",
    "course_stage", "course_review", "reverse_assess", "reverse_outline", "reverse_review",
}


def route_for(role: str, *, lesson_count: int | None = None) -> str:
    if role in DEEP_ROLES:
        return "deep"
    if role in FAST_ROLES:
        return "fast"
    if lesson_count and lesson_count >= 20:
        return "long_course"
    return "balanced"


def prepare(provider: dict[str, Any], role: str, *, lesson_count: int | None = None) -> dict[str, Any]:
    selected = dict(provider)
    route = route_for(role, lesson_count=lesson_count)
    selected["_course_route"] = route
    selected["_route_reason"] = (
        "long_course" if lesson_count and lesson_count >= 20
        else "deep_role" if route == "deep"
        else "fast_role" if route == "fast"
        else "balanced_default"
    )
    selected["_fallback_candidates"] = normalize_fallback_candidates(
        provider.get("fallback_candidates") or provider.get("_fallback_candidates") or []
    )
    # Routing metadata is intentionally separate from reasoning preferences.
    # Existing explicit model-family presets remain authoritative.
    return selected


def normalize_fallback_candidates(value: Any) -> list[dict[str, Any]]:
    """Normalize user-configured fallback entries without accepting secrets from logs.

    Entries may be complete provider dictionaries, a model name, or a session
    reference containing ``model``. A model-only entry inherits the primary
    provider's endpoint and credentials when it is materialized by
    :func:`fallback_provider`.
    """

    if isinstance(value, str):
        value = [value]
    if not isinstance(value, Iterable) or isinstance(value, (bytes, dict)):
        return []
    result: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for item in value:
        if isinstance(item, str):
            candidate = {"model": item.strip()}
        elif isinstance(item, dict):
            candidate = {
                key: deepcopy(raw)
                for key, raw in item.items()
                if key not in {"_fallback_candidates", "fallback_candidates"}
            }
        else:
            continue
        model = str(candidate.get("model") or candidate.get("id") or "").strip()
        provider_id = str(candidate.get("provider_id") or candidate.get("id") or "").strip()
        base_url = str(candidate.get("base_url") or "").strip()
        if not model and not provider_id:
            continue
        identity = (provider_id, model, base_url)
        if identity in seen:
            continue
        seen.add(identity)
        if model:
            candidate["model"] = model
        result.append(candidate)
    return result


def fallback_provider(primary: dict[str, Any], candidate: dict[str, Any], role: str,
                      *, lesson_count: int | None = None) -> dict[str, Any]:
    """Build a bounded fallback provider inheriting safe connection settings."""

    inherited = {
        key: value for key, value in primary.items()
        if not key.startswith("_") and key not in {"fallback_candidates"}
    }
    inherited.update(candidate)
    inherited["_fallback_candidates"] = []
    selected = prepare(inherited, role, lesson_count=lesson_count)
    selected["_fallback_from"] = primary.get("model") or primary.get("provider_id") or ""
    return selected


def fallback_candidates(provider: dict[str, Any], role: str, *,
                        lesson_count: int | None = None) -> list[dict[str, Any]]:
    """Return materialized fallback candidates in configured order."""

    primary = prepare(provider, role, lesson_count=lesson_count)
    return [
        fallback_provider(primary, candidate, role, lesson_count=lesson_count)
        for candidate in primary.get("_fallback_candidates", [])
    ]


def is_fallbackable(error: BaseException) -> bool:
    """Transport, deadline, rate-limit and protocol failures may switch model."""

    name = type(error).__name__.casefold()
    text = str(error).casefold()
    return (
        "transient" in name
        or "deadline" in name
        or "timeout" in name
        or "unexpectedreasoning" in name
        or "upstreameof" in name
        or "rate" in text
        or "429" in text
        or "gateway" in text
        or "tempor" in text
    )


def describe(provider: dict[str, Any], role: str, *, lesson_count: int | None = None) -> dict[str, Any]:
    selected = prepare(provider, role, lesson_count=lesson_count)
    return {
        "route": selected["_course_route"],
        "reason": selected["_route_reason"],
        "model": selected.get("model"),
        "fallback_candidates": selected.get("_fallback_candidates") or [],
    }
