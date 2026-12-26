"""只读质量报告接口。

报告来自工作区附带的 benchmark JSONL。接口只返回聚合结果和安全的摘要字段，
不会把模型原始输出、环境路径或任何凭据传到前端。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Query

router = APIRouter(prefix="/api/quality", tags=["quality"])


def _result_path() -> Path:
    # routers/quality.py -> app -> backend -> lore-desktop -> Lore-app -> repo root
    return Path(__file__).resolve().parents[5] / "docs" / "model-benchmark-results" / "benchmark-staged.jsonl"


def _load_rows() -> tuple[list[dict[str, Any]], list[tuple[str, str]]]:
    path = _result_path()
    if not path.is_file():
        return [], []
    rows: list[dict[str, Any]] = []
    selected: list[tuple[str, str]] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if value.get("kind") == "selection":
            selected = [(str(item[0]), str(item[1])) for item in value.get("models", []) if isinstance(item, list) and len(item) == 2]
        elif isinstance(value, dict) and value.get("model"):
            rows.append(value)
    return rows, selected


def _summary(family: str, model: str, rows: list[dict[str, Any]]) -> dict[str, Any]:
    selected = [row for row in rows if row.get("family") == family and row.get("model") == model]
    successful = [row for row in selected if row.get("returncode") == 0 and row.get("status", "success") in {"success", "approved", "ready", None}]
    timed_out = [row for row in selected if "timed out" in "\n".join(row.get("stderr_tail", [])).lower() or row.get("status") == "timeout"]
    token_rows = [row.get("metrics", {}) for row in selected if isinstance(row.get("metrics"), dict)]
    total_tokens = sum(
        int(metric.get("total_tokens", 0) or (
            int(metric.get("prompt_tokens", 0) or 0)
            + int(metric.get("completion_tokens", 0) or 0)
        ))
        for metric in token_rows
    )
    estimated_cost = sum(
        float(
            (row.get("metrics") or {}).get("estimated_cost_usd")
            if isinstance(row.get("metrics"), dict)
            and (row.get("metrics") or {}).get("estimated_cost_usd") is not None
            else (row.get("cost") or {}).get("estimated_cost", 0)
        )
        for row in selected
        if isinstance(row.get("cost"), dict) or isinstance(row.get("metrics"), dict)
    )
    seconds = [float(row.get("seconds_wall", 0) or 0) for row in selected]
    return {
        "family": family,
        "model": model,
        "runs": len(selected),
        "successes": len(successful),
        "success_rate": round(len(successful) / len(selected), 3) if selected else 0,
        "timeouts": len(timed_out),
        "short_runs": sum(1 for row in selected if row.get("length") == "short"),
        "long_runs": sum(1 for row in selected if row.get("length") == "30_lessons"),
        "total_tokens": total_tokens,
        "estimated_cost_usd": round(estimated_cost, 6),
        "pricing_status": (
            "priced" if any(isinstance(row.get("metrics"), dict) and
                            (row.get("metrics") or {}).get("estimated_cost_usd") is not None
                            for row in selected)
            else "unpriced"
        ),
        "avg_seconds": round(sum(seconds) / len(seconds), 2) if seconds else 0,
        "schema_failures": sum(int(metric.get("schema_failures", 0) or 0) for metric in token_rows),
        "fact_failures": sum(int(metric.get("fact_failures", 0) or 0) for metric in token_rows),
        "revisions": sum(int(metric.get("revisions", 0) or 0) for metric in token_rows),
        "delivered": len(successful),
    }


@router.get("/benchmark")
def benchmark_report() -> dict[str, Any]:
    rows, selected = _load_rows()
    models = [_summary(family, model, rows) for family, model in selected]
    delivered_runs = sum(int(item["delivered"]) for item in models)
    timed_out_runs = sum(int(item["timeouts"]) for item in models)
    for item in models:
        item.pop("delivered", None)
    return {
        "available": bool(rows),
        "source": "benchmark-staged.jsonl",
        "matrix": {"short_runs_per_model": 3, "long_runs_per_model": 1, "target_models": 5},
        "completed_runs": len(rows),
        "delivered_runs": delivered_runs,
        "timed_out_runs": timed_out_runs,
        "models": models,
    }


@router.get("/courses/{slug}")
def course_quality(
    slug: str,
    workspace: str | None = None,
    sample_size: int = Query(5, ge=1, le=20),
    seed: str | None = None,
) -> dict[str, Any]:
    """Return a deterministic sampled quality report for an existing course."""
    from .. import course_compiler, course_facts, course_research, curriculum_store as cs, glossary
    from ..common import optional_workspace, require_subject
    from ..course_gates import evaluate_course_quality, quality_projection
    from ..workspace_ctx import bind

    with bind(optional_workspace(workspace)):
        require_subject(slug)
        base = cs.subject_dir(slug)
        facts = course_facts.load(base)
        if facts is None:
            return {"available": False, "slug": slug}
        curriculum = quality_projection(facts)
        outlines = facts.outlines()
        research = course_research.load(base)
        if research and research.evidence_hash() == facts.research_hash:
            curriculum["research_evidence"] = [
                {
                    "fetched_on": item.fetched_on,
                    "content_hash": item.content_hash,
                    "source_type": item.source_type,
                }
                for item in research.evidence_chunks
            ]
        lesson_map: dict[str, dict[str, Any]] = {}
        for index, row in enumerate(outlines, 1):
            node_id = str(row.get("id") or "")
            verified = bool(node_id) and (
                course_compiler.verified(base, index, node_id, facts, outlines=outlines)
                or course_compiler.verified(base, index, node_id, facts)
            )
            page, quiz, _, _, source = course_compiler.paths(index, node_id)
            marker = base / course_compiler.manifest_path(node_id)
            lesson = lesson_map[node_id] = {}
            if not verified:
                if not marker.exists() and not (base / page).exists() and not (base / source).exists():
                    lesson["issue"] = "尚未生成课件"
                elif not (base / page).exists():
                    lesson["issue"] = "正文文件缺失"
                else:
                    lesson["issue"] = "课件校验失败"
                continue
            try:
                manifest = course_compiler.ArtifactManifest.model_validate_json(marker.read_bytes())
                if manifest.source_kind == "markdown":
                    lesson["body"] = (base / page).read_text(encoding="utf-8")
                else:
                    spec = course_compiler.LessonSpec.model_validate_json((base / source).read_bytes())
                    lesson["body"] = f"{spec.explain.body}\n\n{spec.example.body}"
            except (OSError, ValueError):
                lesson["issue"] = "课件正文读取失败"
                continue
            try:
                bank = json.loads((base / quiz).read_text(encoding="utf-8"))
                if not isinstance(bank, dict):
                    raise ValueError("题库格式错误")
                exercises = [
                    {**item, "anchor": anchor}
                    for anchor, items in bank.items()
                    if isinstance(items, list)
                    for item in items
                    if isinstance(item, dict)
                ]
                lesson["exercises"] = exercises
            except (OSError, ValueError):
                lesson["quiz_issue"] = "题库读取失败"
            try:
                terms = glossary.for_lesson(
                    glossary.load(base), curriculum["nodes"][index - 1].get("concepts") or []
                )
            except (OSError, ValueError, KeyError, IndexError, TypeError):
                continue
            lesson["terms"] = terms
        if lesson_map:
            curriculum["lessons"] = lesson_map
        return {
            "available": True,
            "slug": slug,
            "quality": evaluate_course_quality(
                curriculum,
                sample_size=sample_size,
                seed=seed or course_facts.digest(facts)[:16],
            ),
        }
