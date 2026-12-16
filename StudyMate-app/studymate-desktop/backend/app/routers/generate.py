"""HTTP endpoints for course planning."""
from __future__ import annotations

import uuid

from fastapi import APIRouter

from .. import course_planning, workspace_ctx
from ..common import optional_workspace
from ..course_planning import LearningIntent
from ..models import GenerateCourseRequest

router = APIRouter(prefix="/api", tags=["generate"])


@router.post("/courses/learn")
async def learn(intent: LearningIntent, workspace: str | None = None):
    with workspace_ctx.bind(optional_workspace(workspace)):
        return await course_planning.plan_learning_course(intent, slug="course-" + uuid.uuid4().hex[:12])


@router.post("/courses/generate")
async def generate_course(payload: GenerateCourseRequest, workspace: str | None = None):
    """M4 向导：可选 `?workspace=` 指定落点工作区（不传则发现链的工作区）。"""
    if workspace is None or not str(workspace).strip():
        return await course_planning.generate_course(payload)
    # 只有显式传值才改绑定：未传时保留调用者已绑定的工作区，不 bind(None) 清掉它
    with workspace_ctx.bind(optional_workspace(str(workspace))):
        return await course_planning.generate_course(payload)


