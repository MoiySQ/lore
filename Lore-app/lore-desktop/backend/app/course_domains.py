"""Ordered, immutable domain policies shared by research, planning and migration."""
from __future__ import annotations

from dataclasses import dataclass
import re


@dataclass(frozen=True)
class DomainRule:
    domain_id: str
    pattern: str
    artifact_mode: str
    verification_mode: str
    risk_level: str
    source_policy: tuple[str, ...]
    toolchain: tuple[str, ...] = ()
    focus: str = ""

    def profile(self) -> dict:
        return dict(domain_id=self.domain_id, artifact_mode=self.artifact_mode,
                    verification_mode=self.verification_mode, risk_level=self.risk_level,
                    source_policy=list(self.source_policy), toolchain=list(self.toolchain))


# ASCII boundaries allow e.g. “用Python读取CSV” but reject “build” as UI.
RULES = (
    DomainRule("security", r"网络安全|渗透测试|\b(?:cybersecurity|security|pentest)\b",
               "授权实验记录", "hybrid", "high", ("标准", "官方安全文档"), ("隔离实验环境",)),
    DomainRule("data", r"数据分析|数据清洗|统计分析|\b(?:csv|spreadsheet|data analysis)\b",
               "数据报告", "hybrid", "medium", ("官方文档", "公开数据集", "教材"), ("表格工具或解释器",)),
    DomainRule("math", r"数学|函数图像|代数|几何|\b(?:calculus|mathematics)\b",
               "推导与解题记录", "hybrid", "low", ("教材", "数学参考资料"), ("计算器",)),
    DomainRule("programming", r"编程|程序设计|程序开发|开发|代码|\b(?:python\d*|javascript|typescript|html5?|css3?)\b",
               "可运行作品", "hybrid", "medium", ("官方文档", "官方项目仓库"), ("解释器或浏览器",)),
    DomainRule("network", r"网络|\b(?:network|tcp|https?)\b",
               "实验记录", "hybrid", "medium", ("标准", "官方文档"), ("浏览器或实验环境",)),
    DomainRule("language", r"英语|语言|\benglish\b", "阅读与表达作品", "rubric", "low",
               ("教材", "原文材料"), focus=r"英[语文](?:技术)?(?:文档|阅读|写作|口语|听力)"),
    DomainRule("office", r"办公", "交付文档", "rubric", "low", ("标准", "官方文档"),
               focus=r"项目管理|交付计划|\bproject management\b"),
    DomainRule("design", r"设计|作品集|\b(?:ui|design)\b", "作品集", "rubric", "low",
               ("设计规范", "官方文档"), focus=r"界面设计|视觉设计|\bui\s*设计"),
)


def select_domain(goal: str, rules: tuple[DomainRule, ...] = RULES) -> dict:
    for field in ("focus", "pattern"):
        for rule in rules:
            pattern = getattr(rule, field)
            if pattern and re.search(pattern, goal, re.ASCII | re.IGNORECASE):
                return rule.profile()
    return {}
