"""Explicit lesson limits and validated entry points for the course compiler."""
from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Literal

from fastapi import HTTPException
from pydantic import BaseModel, Field

from . import course_pipeline
from . import curriculum_store as cs
from .common import require_provider
from .course_facts import LearningContract


class LearningIntent(BaseModel):
    goal: str = Field(min_length=1, max_length=600)
    level: Literal["自动判断", "零基础", "有基础"] = "自动判断"
    web_search: bool = True
    depth: Literal["自动", "精简", "深入"] = "自动"
    contract: LearningContract | None = None
    # Optional soft budget in USD. The runtime stops before starting another
    # provider call once the accumulated estimate reaches this ceiling.
    budget_usd: float | None = Field(default=None, gt=0, le=1000)


class PlanningCancelled(Exception):
    """Propagate cancellation without translating it into a provider failure."""


def time_boxed(goal: str) -> bool:
    duration = r"[零一二两三四五六七八九十百\d]+\s*(?:分钟|小时|天|周|个月)"
    bounded = re.search(
        r"短课|速成|速览|体验课|快速入门"
        rf"|(?:限时|总共|总计|只有|只学|仅学|用时|控制在|学时|周期)[：:\s]*{duration}"
        rf"|{duration}(?:之?内|学完|学会|完成|入门|速成)", goal)
    return bool(bounded or any(_lesson_budget(goal)))


def project_track(goal: str) -> bool:
    return not time_boxed(goal) and bool(re.search(
        r"工具箱|工具集|完整项目|工程化|生产级|端到端|(?:开发|搭建|构建|实现|做出|做一个|编写|独立完成).{0,24}"
        r"(?:系统|平台|应用|网站|客户端|游戏|服务端|项目|软件|框架|工具链|App\b)", goal, re.I))


_COUNT = r"(?:[1-9]\d{0,2}|[一二两三四五六七八九]?十[一二三四五六七八九]?|[一二两三四五六七八九])"
_UNIT = r"(?:课时|节课?|讲|章|课(?!程))"


def _number(text: str) -> int:
    if text.isdigit():
        return int(text)
    tens, sep, ones = text.replace("两", "二").partition("十")
    digits = "零一二三四五六七八九"
    if not sep:
        return digits.index(tens)
    return 10 * digits.index(tens or "一") + digits.index(ones or "零")


def _lesson_budget(goal: str) -> tuple[int | None, int | None]:
    pattern = rf"(?<![\d.第十百])({_COUNT})\s*(?:{_UNIT}?\s*[-~～—至到]\s*({_COUNT})\s*)?{_UNIT}"
    low = high = None
    for match in re.finditer(pattern, goal):
        before, after = goal[:match.start()], goal[match.end():]
        if re.search(r"(?:第|每[天周次日月章]|一天|一周)\s*(?:学完|学习|学|安排|上|完成|看)?\s*$", before):
            continue
        count = _number(match[1])
        if match[2]:
            return count, _number(match[2])
        if re.search(r"(?:最多|不超过|上限|至多)\s*$", before) or re.match(r"\s*(?:以内|之内|以下|内)", after):
            high = count
        elif re.search(r"(?:至少|不少于|下限|最少)\s*$", before) or re.match(r"\s*以上", after):
            low = count
        else:
            return count, count
    return low, high


def requested_count(goal: str) -> int | None:
    low, high = _lesson_budget(goal)
    if low and high and 1 <= low <= high:
        return (low + high) // 2
    return None


_SCOPE_SPLIT = re.compile(r"[、，,；;]")
_SCOPE_PAREN = re.compile(r"[（(][^（）()]*[）)]")


def lesson_scope_units(must_have: list[str] | tuple[str, ...]) -> int:
    """Estimate how many teachable topics the contract's must-have list packs.

    A must-have bullet often bundles several independent topics (for example
    "对抗样本、数据投毒、模型窃取、提示注入").  Automatic sizing has to follow
    that scope rather than the bullet count, otherwise a broad multi-track goal
    is squeezed into a handful of 45-minute lessons and the independent reviewer
    rightly rejects every outline as overloaded while the fixed lesson count
    makes the requested split impossible.
    """
    units = 0
    for item in must_have:
        text = _SCOPE_PAREN.sub("", str(item))
        parts = [part.strip() for part in _SCOPE_SPLIT.split(text) if part.strip()]
        units += max(1, len(parts))
    return max(1, units)


@dataclass(frozen=True)
class PlanningStrategy:
    count: int | None
    low: int | None
    high: int | None
    depth: str

    @classmethod
    def select(cls, intent: LearningIntent, contract: LearningContract) -> PlanningStrategy:
        low, high = _lesson_budget(intent.goal)
        count = requested_count(intent.goal)
        if not count and contract.lessons and (intent.contract or low or high):
            count = min(max(contract.lessons, low or 1), high or 120)
        return cls(count, low, high, route_depth(intent))

    @property
    def roles(self) -> tuple[str, ...]:
        return () if self.count and self.count <= 5 else ("project", "discipline", "teaching")

    @property
    def candidate_limit(self) -> int:
        return min(40, max(3, self.count or self.low or (12 if self.depth == "深入" else 8)))

    def lesson_count(self, size: int, units: int | None = None) -> int:
        base = size if units is None else units
        derived = {"深入": max(24, size * 2), "项目": max(12, size), "精简": 4}.get(self.depth, max(2, base))
        count = min(max(self.count or min(derived, 48), self.low or 1), self.high or 120)
        if not 1 <= count <= 120 or (self.low and count < self.low):
            raise HTTPException(422, "请把单门课程安排在 1 到 120 课内。")
        return count


def _planning_count(goal: str) -> int | None:
    low, _ = _lesson_budget(goal)
    return requested_count(goal) or (low if low and low >= 25 else None)


def route_depth(intent: LearningIntent) -> str:
    goal = intent.goal
    if time_boxed(goal):
        return "深入" if (_planning_count(goal) or 0) >= 25 else "按需"
    if intent.depth != "自动":
        return intent.depth
    complex_goal = re.search(r"工具箱|工具集|生产级|工程化|从零到|深入|精通|系统掌握|高级|完整项目|端到端", goal)
    skills = sum(bool(re.search(pattern, goal, re.I)) for pattern in (
        r"测试|unittest", r"命令行|CLI", r"异常|容错|边界", r"统计|数据分析", r"导出|报告",
        r"部署|打包", r"并发|性能", r"数据库|持久化", r"插件|扩展", r"界面|GUI",
    ))
    if project_track(goal):
        return "深入" if complex_goal or skills >= 3 else "项目"
    return "按需"


async def plan_learning_course(
    intent: LearningIntent,
    *,
    slug: str,
    check_cancel: Callable[[], None] | None = None,
    update_stage: Callable[[str], None] | None = None,
    provider: dict[str, Any] | None = None,
):
    if not intent.goal.strip():
        raise HTTPException(422, "请选择一个方向或说说想学什么")
    if not cs.is_valid_slug(slug):
        raise HTTPException(422, "slug 格式非法：只允许小写字母、数字，用连字符分隔")
    if cs.subject_dir(slug).exists():
        raise HTTPException(409, f"slug 已存在：{slug}")
    low, high = _lesson_budget(intent.goal)
    if (low or 1) > min(high or 120, 120):
        raise HTTPException(422, "请把单门课程安排在 1 到 120 课内，并检查课时范围。")
    check = check_cancel or (lambda: None)
    check()
    return await course_pipeline.plan(intent, slug, provider if provider is not None else require_provider(),
                                      update_stage or (lambda stage: None), check)
