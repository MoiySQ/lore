"""Deterministic fact-basis checks shared by generation and review."""
from __future__ import annotations

from typing import Any

from .course_facts import digest


def bind_research(research: Any, expected_hash: str) -> dict:
    """Return only evidence bound to the course facts hash.

    A stale search result is treated as unavailable. Device information and
    query metadata are intentionally excluded from lesson fact review.
    """
    if research is None or research.evidence_hash() != expected_hash:
        return {"status": "unverified", "evidence_chunks": [], "binding": None}
    context = research.model_context()
    chunks = context.get("evidence_chunks") or []
    return {
        "status": "verified" if chunks else "unverified",
        "evidence_chunks": chunks,
        "binding": digest(chunks),
    }


def verify_result_task(task: Any) -> list[dict[str, str]]:
    """Check deterministic output facts already present in a ResultTask."""
    problems: list[dict[str, str]] = []
    outputs = getattr(task, "outputs", []) or []
    explanation = str(getattr(task, "explanation", "") or "")
    for output in outputs:
        name = str(getattr(output, "name", "") or "")
        value = str(getattr(output, "value", "") or "").strip()
        if name and value and value.isdigit():
            import re
            assignments = re.findall(rf"{re.escape(name)}s*=s*(d+)", explanation)
            if assignments and assignments[-1] != value:
                problems.append({
                    "code": "result_basis_conflict",
                    "field": "activities.apply",
                    "detail": f"{name} 的标准值与解析中的明确赋值冲突",
                })
    return problems
