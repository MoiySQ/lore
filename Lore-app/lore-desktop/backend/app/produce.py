"""Shared delivery checks for the course graph, reader, exercises and chat."""
from __future__ import annotations

from pathlib import Path

from . import course_compiler as compiler, course_facts, curriculum_store as cs
from .lesson_paths import lab_rel, lab_solution_rel, lesson_rel


def existing_lesson_page(base: Path, index: int, node_id: str) -> Path:
    return base / lesson_rel(index, node_id, "md")


def lesson_availability(base: Path, index: int, node_id: str, kind: str) -> dict:
    required = (*compiler.paths(index, node_id), compiler.manifest_path(node_id))
    if compiler.verified(base, index, node_id):
        return {"state": "ready", "missing": []}
    missing = [path for path in required if not (base / path).is_file()]
    return {"state": "unprepared" if len(missing) == len(required) else "missing",
            "missing": missing or [compiler.manifest_path(node_id)]}


def workspace_of_subject(base: Path) -> Path:
    return base.parents[2]


def _curriculum_of(base: Path, slug: str) -> list[dict]:
    return (cs.get_curriculum(slug) or {}).get("nodes", [])


async def run_produce(base: Path, slug: str, node_id: str, provider, emit, *, regenerate=False):
    from .course_pipeline import design
    await design(base, slug, node_id, provider, emit, regenerate=regenerate)
