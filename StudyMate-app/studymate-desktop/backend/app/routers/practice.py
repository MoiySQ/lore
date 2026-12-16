"""Practice grading HTTP entry point."""
from __future__ import annotations

from fastapi import APIRouter

from ..common import require_node
from ..models import GradeRequest
from ..services.grading import grade_attempt
from .courses import bound_workspace

router = APIRouter(prefix="/api", tags=["practice"])


@router.post("/courses/{slug}/nodes/{node_id}/grade")
async def grade_answer(
    slug: str, node_id: str, payload: GradeRequest, workspace: str | None = None
) -> dict:
    with bound_workspace(workspace):
        require_node(slug, node_id)
    return await grade_attempt(payload)
