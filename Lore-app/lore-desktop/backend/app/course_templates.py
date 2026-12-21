"""Versioned teaching and answer templates shared by generation and runtime."""
from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation


VERSION = "templates.1"


@dataclass(frozen=True)
class LessonTemplate:
    id: str
    explain: str
    example: str

    def context(self) -> dict:
        return {"id": self.id, "version": VERSION, "explain": self.explain, "example": self.example}


TEMPLATES = {
    item.id: item for item in (
        LessonTemplate("concept", "问题情境、定义、关键区别、反例", "最小示例、判断依据、变换条件"),
        LessonTemplate("operation", "环境检查、操作原理、可观察现象", "最小操作、结果核对、常见错误排查"),
        LessonTemplate(
            "construction",
            "真实问题、环境准备、输入输出契约、设计分解、关键实现、故障排查",
            "完整最小实现、setup/verify 命令、运行结果、变式与测试、可交付物",
        ),
        LessonTemplate("data", "数据结构、字段含义、处理规则、异常边界", "小规模数据、逐步计算、结果解释与复核"),
        LessonTemplate("reasoning", "命题、已知条件、推理依据、适用边界", "逐步推导、反例、变式验证"),
        LessonTemplate("delivery", "需求、约束、方案比较、交付证据", "阶段交付、验收核对、合理替代方案与迁移"),
    )
}


def select(scope: dict) -> LessonTemplate:
    kinds = {card.kind for card in scope["capabilities"] if card.id in scope["lesson"]["teaches"]}
    domain = scope["domain"].domain_id
    if scope["lesson"]["checkpoint"] and ("construction" in kinds or domain in {"design", "office", "language"}):
        return TEMPLATES["delivery"]
    if domain == "data":
        return TEMPLATES["data"]
    if domain == "math":
        return TEMPLATES["reasoning"]
    if "construction" in kinds:
        return TEMPLATES["construction"]
    if "procedure" in kinds or domain in {"programming", "network", "security"}:
        return TEMPLATES["operation"]
    return TEMPLATES["concept"]


def compare_result(answer: str, expected: str, policy: str = "exact_result", tolerance: str | None = None) -> bool:
    def normalize(text: str) -> str:
        return text.replace("\r\n", "\n").replace("\r", "\n").rstrip("\n")

    if policy == "tolerance_result":
        try:
            actual, target, margin = Decimal(answer.strip()), Decimal(expected), Decimal(tolerance or "")
            return (actual.is_finite() and target.is_finite() and margin.is_finite()
                    and margin > 0 and abs(actual - target) <= margin)
        except (InvalidOperation, ValueError):
            return False
    return normalize(answer) == normalize(expected)
