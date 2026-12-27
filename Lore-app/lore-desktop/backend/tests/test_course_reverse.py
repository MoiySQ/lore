from __future__ import annotations

import asyncio

import pytest

from app.course_reverse import (
    ReverseAssessment,
    ReverseError,
    ReverseOutline,
    ReverseReview,
    validate_reverse_outline,
    validate_reverse_review,
)
from types import SimpleNamespace


def _assessment() -> ReverseAssessment:
    return ReverseAssessment.model_validate(
        {
            "task": "独立编写日志审计工具并提交运行记录",
            "evidence": "命令、输出与说明一致，能处理陌生日志",
            "failure": "遗漏坏行或计数错误",
            "checks": [
                {"key": "parse", "action": "读取并统计日志", "evidence": "输出各级计数", "final": False},
                {"key": "handle", "action": "隔离坏行并给出提示", "evidence": "坏行不中断并列出", "final": False},
                {"key": "final", "action": "在陌生日志上交付完整报告", "evidence": "报告字段齐全可复核", "final": True},
            ],
        }
    )


def _outline(requires: list[int]) -> ReverseOutline:
    titles = ["统计日志级别", "隔离坏行", "陌生日志综合交付"]
    stages = ["基础统计", "边界处理", "综合交付"]
    assesses = [["parse"], ["handle"], ["final"]]
    return ReverseOutline.model_validate(
        {
            "terms": [
                {"key": "log", "term": "日志", "aliases": [], "meaning": "记录程序运行事件的文件",
                 "purpose": "通过记录判断程序运行情况", "example": "读取 app.log", "misconception": "把日志当成代码"},
            ],
            "environments": [
                {"key": "shell", "name": "本地终端", "kind": "generic", "purpose": "运行日志处理脚本",
                 "setup": ["打开终端"], "verify": ["能运行 Python"], "cleanup": ["关闭终端"], "recover": ["重新打开终端"]},
            ],
            "lessons": [
                {
                    "n": index,
                    "title": titles[index - 1],
                    "requires": requires if index == 3 else ([1] if index == 2 else []),
                    "stage": stages[index - 1],
                    "demo": f"演示第 {index} 课的操作步骤",
                    "practice": f"独立完成第 {index} 课的实操任务",
                    "evidence": f"提交第 {index} 课的输出结果",
                    "recover": f"回看第 {index} 课示范排查",
                    "assesses": assesses[index - 1],
                    "terms": ["log"] if index == 1 else [],
                    "environment": "shell",
                }
                for index in range(1, 4)
            ]
        }
    )


def test_new_stage_must_carry_forward_previous_stage_capability():
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(_outline([1]), _assessment(), 3)
    assert error.value.code == "outline_stage"
    assert "必须包含上一阶段" in str(error.value)


def test_new_stage_may_depend_on_any_lesson_of_previous_stage():
    validate_reverse_outline(_outline([2]), _assessment(), 3)
    validate_reverse_outline(_outline([1, 2]), _assessment(), 3)


def _four_lesson_outline(final_requires: list[int]) -> ReverseOutline:
    rows = [
        (1, "统计日志级别", [], "基础统计", [], "演示统计日志级别", "独立统计日志级别", "提交级别计数"),
        (2, "隔离坏行", [1], "基础统计", ["parse"], "演示隔离坏行", "独立隔离坏行", "提交坏行清单"),
        (3, "汇总审计报告", [2], "边界处理", ["handle"], "演示汇总报告", "独立汇总报告", "提交报告样例"),
        (4, "陌生日志综合交付", final_requires, "边界处理", ["final"], "演示完整交付", "独立完整交付", "提交完整报告"),
    ]
    return ReverseOutline.model_validate({
        "terms": [
            {"key": "log", "term": "日志", "aliases": [], "meaning": "记录程序运行事件的文件",
             "purpose": "通过记录判断程序运行情况", "example": "读取 app.log", "misconception": "把日志当成代码"},
        ],
        "environments": [
            {"key": "shell", "name": "本地终端", "kind": "generic", "purpose": "运行日志处理脚本",
             "setup": ["打开终端"], "verify": ["能运行 Python"], "cleanup": ["关闭终端"], "recover": ["重新打开终端"]},
        ],
        "lessons": [
            {"n": n, "title": title, "requires": requires, "stage": stage, "assesses": assesses,
             "demo": demo, "practice": practice, "evidence": evidence, "recover": f"回看第 {n} 课示范排查",
             "terms": ["log"] if n == 1 else [], "environment": "shell"}
            for n, title, requires, stage, assesses, demo, practice, evidence in rows
        ],
    })


def test_every_lesson_must_reach_the_final_lesson_through_requires():
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(_four_lesson_outline([2]), _assessment(), 4)
    assert error.value.code == "outline_requires"
    assert "没有被最后一课" in str(error.value)
    assert "第 3 课" in str(error.value)


def test_full_prerequisite_chain_to_final_lesson_is_accepted():
    validate_reverse_outline(_four_lesson_outline([3]), _assessment(), 4)
    validate_reverse_outline(_four_lesson_outline([1, 2, 3]), _assessment(), 4)


def test_outline_requires_declared_terms_and_environments():
    raw = _outline([2]).model_dump()
    raw["terms"] = []
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(ReverseOutline.model_validate(raw), _assessment(), 3)
    assert error.value.code == "outline_terms"
    assert "至少 1 个" in str(error.value)

    raw = _outline([2]).model_dump()
    raw["environments"] = []
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(ReverseOutline.model_validate(raw), _assessment(), 3)
    assert error.value.code == "outline_environment"

    raw = _outline([2]).model_dump()
    raw["lessons"][1]["terms"] = ["ghost"]
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(ReverseOutline.model_validate(raw), _assessment(), 3)
    assert "未声明的术语" in str(error.value)

    raw = _outline([2]).model_dump()
    raw["lessons"][1]["environment"] = "ghost"
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(ReverseOutline.model_validate(raw), _assessment(), 3)
    assert "未声明的环境" in str(error.value)


def test_declared_terms_and_environments_must_be_used():
    raw = _outline([2]).model_dump()
    raw["lessons"][0]["terms"] = []
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(ReverseOutline.model_validate(raw), _assessment(), 3)
    assert "没有安排在任何课时" in str(error.value)

    raw = _outline([2]).model_dump()
    raw["environments"].append({**raw["environments"][0], "key": "unused", "name": "未用环境"})
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(ReverseOutline.model_validate(raw), _assessment(), 3)
    assert "没有被任何课时使用" in str(error.value)


def test_reverse_review_blocking_evidence_must_be_verbatim():
    outline = _outline([2])
    contract = SimpleNamespace(deliverable="独立编写日志审计工具并提交运行记录", subject="日志审计", level="零基础")
    fabricated = ReverseReview.model_validate({"findings": [{
        "severity": "blocking", "category": "prerequisites", "evidence": "编造的原文引用",
        "suggestion": "补一课前置", "lessons": [2],
    }]})
    with pytest.raises(ValueError, match="逐字引用"):
        validate_reverse_review(fabricated, outline, _assessment(), contract)

    real = ReverseReview.model_validate({"findings": [{
        "severity": "blocking", "category": "prerequisites", "evidence": "隔离坏行",
        "suggestion": "在第一课先安排坏行识别", "lessons": [1, 2],
    }]})
    validate_reverse_review(real, outline, _assessment(), contract)

    suggestion_only = ReverseReview.model_validate({"findings": [{
        "severity": "minor", "category": "load", "evidence": "任意建议无需引用", "suggestion": "可以更精简",
    }]})
    validate_reverse_review(suggestion_only, outline, _assessment(), contract)


def test_blocking_review_evidence_may_quote_serialized_json():
    outline = _outline([2])
    contract = SimpleNamespace(
        level="零基础",
        model_dump=lambda: {"level": "零基础", "deliverable": "独立编写日志审计工具并提交运行记录"},
    )
    review = ReverseReview.model_validate({"findings": [{
        "severity": "blocking", "category": "assessment",
        "evidence": 'level":"零基础', "suggestion": "在 assessment 中写明可用的起始环境",
        "lessons": [1],
    }]})
    validate_reverse_review(review, outline, _assessment(), contract)


def test_reverse_review_lists_many_affected_lessons():
    ids = list(range(1, 23))
    review = ReverseReview.model_validate({"findings": [{
        "severity": "minor", "category": "load", "evidence": "示例偏多",
        "suggestion": "压缩演示步骤", "lessons": ids,
    }]})
    assert review.findings[0].lessons == ids

    many = [{
        "severity": "minor", "category": "load", "evidence": "示例偏多",
        "suggestion": "压缩演示步骤", "lessons": [1],
    } for _ in range(24)]
    assert len(ReverseReview.model_validate({"findings": many}).findings) == 24


class _ReverseStubRun:
    """Scripted run.call for the review -> revise -> review loop."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.review_round = 0

    async def call(self, provider, role, data, schema, validate=None, **kwargs):
        self.calls.append((role, data))
        if role == "reverse_assess":
            result = _revised_assessment() if "review_feedback" in data else _assessment()
        elif role == "reverse_outline":
            result = _outline([2])
        elif role == "reverse_review":
            self.review_round += 1
            if self.review_round == 1:
                result = ReverseReview.model_validate({"findings": [{
                    "severity": "blocking", "category": "assessment",
                    "evidence": "独立编写日志审计工具并提交运行记录",
                    "suggestion": "在 assessment 中明确日志材料的来源与构造方式",
                    "lessons": [1, 2, 3],
                }]})
            else:
                result = ReverseReview.model_validate({"findings": []})
        else:  # pragma: no cover - the loop only calls these three roles
            raise AssertionError(role)
        if validate is not None:
            validate(result)
        return result


def _revised_assessment() -> ReverseAssessment:
    raw = _assessment().model_dump()
    raw["task"] = "使用课程提供的 sample.log 独立编写日志审计工具并提交运行记录"
    raw["evidence"] = "对课程提供的 sample.log 运行脚本，命令、输出与说明一致"
    return ReverseAssessment.model_validate(raw)


def _reverse_contract():
    return SimpleNamespace(
        deliverable="独立编写日志审计工具并提交运行记录",
        subject="日志审计",
        level="零基础",
        known=[],
        lessons=3,
        minutes_per_lesson=40,
        model_dump=lambda: {"deliverable": "独立编写日志审计工具并提交运行记录", "lessons": 3},
    )


def test_blocking_assessment_finding_revises_assessment_before_regenerating_outline():
    from app.course_reverse import reverse_plan

    run = _ReverseStubRun()
    compiled, assessment, outline = asyncio.run(
        reverse_plan(run, {}, _reverse_contract(), SimpleNamespace(model_dump=lambda: {}), "")
    )
    assert [role for role, _ in run.calls] == [
        "reverse_assess", "reverse_outline", "reverse_review",
        "reverse_assess", "reverse_outline", "reverse_review",
    ]
    revision = run.calls[3][1]
    assert revision["current_assessment"] == run.calls[1][1]["assessment"]
    assert revision["review_round"] == 1
    assert "明确日志材料的来源与构造方式" in revision["review_feedback"]
    assert assessment.task == "使用课程提供的 sample.log 独立编写日志审计工具并提交运行记录"
    assert outline.lessons[2].assesses == ["final"]
    assert compiled["request"]["assessment"]["task"] == assessment.task
    assert len(compiled["request"]["capabilities"]) == 3


class _MultiRoundStubRun:
    """Scripted run.call where outline revisions carry review feedback forward."""

    def __init__(self, blocking_rounds: int):
        self.calls: list[tuple[str, dict]] = []
        self.rules: dict[str, str] = {}
        self.review_round = 0
        self.blocking_rounds = blocking_rounds

    async def call(self, provider, role, data, schema, validate=None, **kwargs):
        self.calls.append((role, data))
        if kwargs.get("repair_rule"):
            self.rules[role] = kwargs["repair_rule"]
        if role == "reverse_assess":
            result = _assessment()
        elif role == "reverse_outline":
            result = _outline([2])
        elif role == "reverse_review":
            self.review_round += 1
            if self.review_round <= self.blocking_rounds:
                result = ReverseReview.model_validate({"findings": [{
                    "severity": "blocking", "category": "load",
                    "evidence": "演示第 2 课的操作步骤",
                    "suggestion": f"压缩第 {self.review_round} 轮指出的第 2 课内容量",
                    "lessons": [2],
                }]})
            else:
                result = ReverseReview.model_validate({"findings": []})
        else:  # pragma: no cover - the loop only calls these three roles
            raise AssertionError(role)
        if validate is not None:
            validate(result)
        return result


def test_outline_revision_carries_current_outline_and_converges_across_rounds():
    from app.course_reverse import reverse_plan

    run = _MultiRoundStubRun(blocking_rounds=3)
    compiled, _assessment_value, _outline_value = asyncio.run(
        reverse_plan(run, {}, _reverse_contract(), SimpleNamespace(model_dump=lambda: {}), "")
    )
    roles = [role for role, _ in run.calls]
    assert roles == ["reverse_assess"] + ["reverse_outline", "reverse_review"] * 4
    revisions = [data for role, data in run.calls if role == "reverse_outline" and "review_feedback" in data]
    assert len(revisions) == 3
    assert [item["review_round"] for item in revisions] == [2, 3, 4]
    for item in revisions:
        assert item["current_outline"]["lessons"][1]["title"] == "隔离坏行"
    assert "压缩第 3 轮指出的第 2 课内容量" in revisions[-1]["review_feedback"]
    assert compiled["review"] == {"findings": []}


def test_blocking_review_after_all_rounds_raises_outline_review():
    from app.course_reverse import reverse_plan

    run = _MultiRoundStubRun(blocking_rounds=10)
    with pytest.raises(ReverseError) as error:
        asyncio.run(reverse_plan(run, {}, _reverse_contract(), SimpleNamespace(model_dump=lambda: {}), ""))
    assert error.value.code == "outline_review"
    assert "仍有 1 个阻断问题" in str(error.value)
    assert [role for role, _ in run.calls].count("reverse_outline") == 5
    assert [role for role, _ in run.calls].count("reverse_review") == 5


def test_outline_revision_converges_on_fifth_attempt_with_capacity_priority():
    from app.course_reverse import reverse_plan

    run = _MultiRoundStubRun(blocking_rounds=4)
    compiled, _assessment_value, _outline_value = asyncio.run(
        reverse_plan(run, {}, _reverse_contract(), SimpleNamespace(model_dump=lambda: {}), "")
    )
    roles = [role for role, _ in run.calls]
    assert roles == ["reverse_assess"] + ["reverse_outline", "reverse_review"] * 5
    # The repair rule sent to reverse_outline must tell the reviser how to
    # resolve conflicting findings: shrink/move first, never pile work onto a
    # full lesson to satisfy a prerequisite suggestion.
    revision_rule = run.rules["reverse_outline"]
    assert "load 意见优先" in revision_rule
    assert "demo 最多 3 个连续步骤" in revision_rule
    assert "超过 minutes_per_lesson" in revision_rule
    assert "不得把新知识点堆进已经排满的课" in revision_rule
    assert "修订后本课不得新增演示步骤" in revision_rule
    assert "本轮课时预算" in revision_rule
    assert "lesson_change" in revision_rule
    review_rule = run.rules["reverse_review"]
    assert "当前预算" in review_rule
    assert "additional_lessons" in review_rule
    assert "不得要求修改 contract.must_have" in review_rule
    assert "大纲不是课件" in review_rule
    assert "不得因为 setup 没有内嵌这些脚本" in review_rule
    assert "必须在 additional_lessons 中填写" in review_rule
    assert "拆分为两课" not in review_rule
    assert "environment 是大纲层的环境契约" in revision_rule
    assert "只能选定一套确定的工具" in revision_rule
    assert "不能同时列多个候选却共用一套参数" in revision_rule
    assert compiled["review"] == {"findings": []}


class _RepeatedReviewRun(_MultiRoundStubRun):
    async def call(self, provider, role, data, schema, validate=None, **kwargs):
        self.calls.append((role, data))
        if kwargs.get("repair_rule"):
            self.rules[role] = kwargs["repair_rule"]
        if role == "reverse_assess":
            result = _assessment()
        elif role == "reverse_outline":
            result = _outline([2])
        elif role == "reverse_review":
            self.review_round += 1
            result = ReverseReview.model_validate({"findings": [{
                "severity": "blocking",
                "category": "requirements",
                "evidence": "演示第 2 课的操作步骤",
                "suggestion": "在阶段二补充数据投毒与后门、模型窃取两课",
                "lessons": [2],
            }]})
        else:  # pragma: no cover
            raise AssertionError(role)
        if validate is not None:
            validate(result)
        return result


def test_identical_blocking_review_with_unchanged_outline_stops_early():
    from app.course_reverse import reverse_plan

    run = _RepeatedReviewRun(blocking_rounds=10)
    with pytest.raises(ReverseError) as error:
        asyncio.run(reverse_plan(run, {}, _reverse_contract(), SimpleNamespace(model_dump=lambda: {}), ""))
    assert error.value.code == "outline_review"
    assert "相同阻断问题且大纲没有修订" in str(error.value)
    roles = [role for role, _ in run.calls]
    assert roles.count("reverse_outline") == 2
    assert roles.count("reverse_review") == 2


def test_reverse_plan_seeds_planning_budget_for_review_rounds():
    from app.course_reverse import reverse_plan

    class _BudgetStubRun(_MultiRoundStubRun):
        def __init__(self):
            super().__init__(blocking_rounds=0)
            self.budget_args = None

        def planning_budget(self, stages, lessons=None):
            self.budget_args = (stages, lessons)

    run = _BudgetStubRun()
    asyncio.run(reverse_plan(run, {}, _reverse_contract(), SimpleNamespace(model_dump=lambda: {}), ""))
    assert run.budget_args == (5, 3)


def test_planning_budget_scales_for_long_reverse_review_rounds():
    from app.course_runtime import Run

    run = Run()
    run.planning_budget(5, 30)
    assert run.limits["requests"] == max(18, 12 + 5 * 6)
    assert run.limits["prompt_tokens"] == 160000 + 30 * 5000
    assert run.limits["completion_tokens"] == 80000 + 30 * 2500
    assert run.limits["seconds"] == max(900, 1200 + 30 * 45)


def _growth_assessment(n_checks: int = 3) -> ReverseAssessment:
    checks = [
        {"key": f"c{index}", "action": f"完成第 {index} 项能力验收", "evidence": f"提交第 {index} 项证据", "final": False}
        for index in range(1, n_checks + 1)
    ]
    checks.append({"key": "final", "action": "完成综合交付", "evidence": "提交完整综合报告", "final": True})
    return ReverseAssessment.model_validate({
        "task": "独立完成日志审计并提交可复核的综合交付报告",
        "evidence": "交付报告与运行证据齐全，结论可由他人复核",
        "failure": "遗漏必需能力或无法复现交付结果",
        "checks": checks,
    })


def _scalable_outline(n: int) -> ReverseOutline:
    checks = ["c1", "c2", "c3"] + [None] * max(0, n - 4) + ["final"]
    return ReverseOutline.model_validate({
        "terms": [
            {"key": "log", "term": "日志", "aliases": [], "meaning": "记录运行事件的文件",
             "purpose": "用于排查问题", "example": "app.log", "misconception": "把日志当代码"},
        ],
        "environments": [
            {"key": "shell", "name": "本地终端", "kind": "generic", "purpose": "运行脚本",
             "setup": ["打开终端"], "verify": ["Python 可运行"], "cleanup": ["关闭终端"], "recover": ["重新打开"]},
        ],
        "lessons": [
            {
                "n": index,
                "title": f"能力模块 {index}",
                "requires": [index - 1] if index > 1 else [],
                "stage": "综合实践",
                "demo": f"演示第 {index} 课的操作步骤",
                "practice": f"独立完成第 {index} 课的实操任务",
                "evidence": f"提交第 {index} 课的输出结果",
                "recover": f"回看第 {index} 课示范排查",
                "assesses": [checks[index - 1]] if checks[index - 1] else [],
                "terms": ["log"] if index == 1 else [],
                "environment": "shell",
            }
            for index in range(1, n + 1)
        ],
    })


class _GrowthStubRun:
    def __init__(self, *, explicit_extra: int | None = None, always_block: bool = False):
        self.calls: list[tuple[str, dict]] = []
        self.rules: dict[str, str] = {}
        self.review_round = 0
        self.explicit_extra = explicit_extra
        self.always_block = always_block

    async def call(self, provider, role, data, schema, validate=None, **kwargs):
        self.calls.append((role, data))
        if kwargs.get("repair_rule"):
            self.rules[role] = kwargs["repair_rule"]
        if role == "reverse_assess":
            result = _growth_assessment()
        elif role == "reverse_outline":
            result = _scalable_outline(int(data["lessons"]))
        elif role == "reverse_review":
            self.review_round += 1
            if self.always_block or self.review_round == 1:
                payload = {
                    "findings": [{
                        "severity": "blocking",
                        "category": "load",
                        "evidence": "演示第 2 课的操作步骤",
                        "suggestion": "第 2 课在 40 分钟内要完成两项独立实操，建议拆为两课",
                        "lessons": [2],
                    }],
                }
                if self.explicit_extra is not None:
                    payload["additional_lessons"] = self.explicit_extra
                result = ReverseReview.model_validate(payload)
            else:
                result = ReverseReview.model_validate({"findings": []})
        else:  # pragma: no cover
            raise AssertionError(role)
        if validate is not None:
            validate(result)
        return result


def test_reviewer_load_split_request_grows_lesson_budget_within_cap():
    from app.course_reverse import reverse_plan

    contract = SimpleNamespace(
        deliverable="完成综合交付",
        subject="日志审计",
        level="零基础",
        known=[],
        lessons=4,
        minutes_per_lesson=40,
        model_dump=lambda: {"deliverable": "完成综合交付", "lessons": 4},
    )
    run = _GrowthStubRun()
    compiled, assessment, outline = asyncio.run(
        reverse_plan(run, {}, contract, SimpleNamespace(model_dump=lambda: {}), "")
    )
    assert contract.lessons == 5
    assert len(outline.lessons) == 5
    outline_calls = [data for role, data in run.calls if role == "reverse_outline"]
    assert [data["lessons"] for data in outline_calls] == [4, 5]
    assert "lesson_change" in outline_calls[1]
    assert "已批准新增 1 课" in outline_calls[1]["review_feedback"]
    assert compiled["request"]["lessons"] == 5
    assert compiled["review"] == {"findings": []}


def test_explicit_lesson_count_blocks_automatic_growth():
    from app.course_reverse import reverse_plan

    contract = SimpleNamespace(
        deliverable="完成综合交付", subject="日志审计", level="零基础", known=[],
        lessons=4, minutes_per_lesson=40,
        model_dump=lambda: {"deliverable": "完成综合交付", "lessons": 4},
    )
    run = _GrowthStubRun(explicit_extra=1, always_block=True)
    with pytest.raises(ReverseError) as error:
        asyncio.run(reverse_plan(
            run, {}, contract, SimpleNamespace(model_dump=lambda: {}), "",
            allow_lesson_growth=False,
        ))
    assert error.value.code == "outline_review"
    assert contract.lessons == 4
    outline_calls = [data for role, data in run.calls if role == "reverse_outline"]
    assert all(data["lessons"] == 4 and "lesson_change" not in data for data in outline_calls)
    assert "本次总课时已锁定" in run.rules["reverse_review"]
    assert "必须在 additional_lessons 中填写" not in run.rules["reverse_review"]


def test_reviewer_split_wording_variants_are_detected():
    from app.course_reverse import _review_requests_lesson_split

    for text in (
        "第 2 课在 40 分钟内要完成两项独立实操，建议拆为两课",
        "将第 8 课拆分为两课，数据投毒与模型窃取分开教学",
        "第 19 课与第 20 课各承担多个独立组件，建议拆分为独立课时",
        "第 8 课的成员推断部分建议拆到独立课时",
        "将第 8 课拆成两节内容更合适",
        "这一课内容严重超载，建议新增一课",
        "该阶段至少增加一课时",
        "建议把第 8 课拆成‘数据投毒’与‘模型窃取’两课",
    ):
        assert _review_requests_lesson_split(text), text
    for text in (
        "无需拆课，可合并重复练习",
        "不得新增课时",
        "不建议拆分为两课",
        "不需要增加课时",
        "不必拆成两课",
        "请把任务拆成 3 步完成课内练习",
        "不要求增加课时，压缩可选内容即可",
        "不能减少课时，但建议拆分为两课",
    ):
        expected = "拆分为两课" in text and "不能减少课时" in text
        assert _review_requests_lesson_split(text) is expected, text


def test_growth_granted_on_last_review_round_gets_extra_cycle():
    from app.course_reverse import reverse_plan

    class LateGrowthRun(_GrowthStubRun):
        async def call(self, provider, role, data, schema, validate=None, **kwargs):
            self.calls.append((role, data))
            if kwargs.get("repair_rule"):
                self.rules[role] = kwargs["repair_rule"]
            if role == "reverse_assess":
                result = _growth_assessment()
            elif role == "reverse_outline":
                result = _scalable_outline(int(data["lessons"]))
            elif role == "reverse_review":
                self.review_round += 1
                if self.review_round <= 4:
                    payload = {
                        "findings": [{
                            "severity": "blocking",
                            "category": "requirements",
                            "evidence": "演示第 2 课的操作步骤",
                            "suggestion": f"请把第 2 课的产出验收写具体（第 {self.review_round} 轮）",
                            "lessons": [2],
                        }],
                    }
                elif self.review_round == 5:
                    payload = {
                        "findings": [{
                            "severity": "blocking",
                            "category": "load",
                            "evidence": "独立完成第 2 课的实操任务",
                            "suggestion": "第 2 课在 40 分钟内要完成两项独立实操，建议拆分为独立课时",
                            "lessons": [2],
                        }],
                    }
                else:
                    payload = {"findings": []}
                result = ReverseReview.model_validate(payload)
            else:  # pragma: no cover
                raise AssertionError(role)
            if validate is not None:
                validate(result)
            return result

    contract = SimpleNamespace(
        deliverable="完成综合交付",
        subject="日志审计",
        level="零基础",
        known=[],
        lessons=4,
        minutes_per_lesson=40,
        model_dump=lambda: {"deliverable": "完成综合交付", "lessons": 4},
    )
    run = LateGrowthRun()
    compiled, _assessment_value, outline = asyncio.run(
        reverse_plan(run, {}, contract, SimpleNamespace(model_dump=lambda: {}), "")
    )
    assert run.review_round == 6
    assert contract.lessons == 5
    assert len(outline.lessons) == 5
    assert [role for role, _ in run.calls].count("reverse_outline") == 6
    outline_calls = [data for role, data in run.calls if role == "reverse_outline"]
    assert [data["lessons"] for data in outline_calls] == [4, 4, 4, 4, 4, 5]
    # The last planned round grants the growth and must not raise before the
    # reviser gets a chance to emit the split outline.
    assert compiled["review"] == {"findings": []}


def test_stage_cannot_reappear_after_it_ended():
    raw = _four_lesson_outline([3]).model_dump()
    raw["lessons"][3]["stage"] = "基础统计"
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(ReverseOutline.model_validate(raw), _assessment(), 4)
    assert error.value.code == "outline_stage"
    assert "阶段不能中断后重新出现" in str(error.value)


def test_engine_compile_rejection_is_retried_with_feedback(monkeypatch):
    from app import course_reverse

    real_compile = course_reverse.compile_reverse
    attempts: list[int] = []

    def flaky_compile(*args, **kwargs):
        attempts.append(1)
        if len(attempts) == 1:
            raise ReverseError("engine_reject", "反推引擎校验未通过：milestone_carry_forward（阶段未承接）")
        return real_compile(*args, **kwargs)

    monkeypatch.setattr(course_reverse, "compile_reverse", flaky_compile)
    run = _MultiRoundStubRun(blocking_rounds=0)
    compiled, _assessment_value, _outline_value = asyncio.run(
        course_reverse.reverse_plan(run, {}, _reverse_contract(), SimpleNamespace(model_dump=lambda: {}), "")
    )
    assert len(attempts) == 2
    revision = [data for role, data in run.calls if role == "reverse_outline"][1]
    assert "里程碑" in revision["review_feedback"] or "milestone_carry_forward" in revision["review_feedback"]
    assert compiled["review"] == {"findings": []}

def test_misquoted_command_returns_exact_repair_hint_without_accepting_it():
    source = '执行 python -c "import sys, pathlib; print(sys.version_info[0])"，输出包含 3。'
    review = ReverseReview.model_validate({"findings": [{
        "severity": "blocking", "category": "prerequisites", "evidence": source.replace("执行", "运行"),
        "suggestion": "先提供可照抄步骤", "lessons": [1],
    }]})
    with pytest.raises(ValueError) as error:
        validate_reverse_review(review, _outline([2]), _assessment(), {"setup": source})
    assert source in str(error.value)


def test_short_plan_review_budget_and_message():
    from app.course_runtime import Run
    from app.errors import course_user_error, sanitize_course_job_error
    from fastapi import HTTPException
    run = Run()
    run.planning_budget(5, 3)
    run.stats.update(prompt_tokens=189913, requests=8)
    assert run.remaining("reverse_review") > 0
    run.stats["prompt_tokens"] = run.limits["prompt_tokens"]
    with pytest.raises(HTTPException) as error:
        run.remaining("reverse_review")
    message = sanitize_course_job_error(course_user_error(error.value)[1])
    assert "大纲审校" in message and "输入" in message
    limited = Run(limits={"prompt_tokens": 100})
    limited.planning_budget(5, 3)
    assert limited.limits["prompt_tokens"] == 100


@pytest.mark.parametrize("count,compact", [(3, False), (30, True)])
def test_compact_outline_only_for_long_course(count, compact):
    from app.course_reverse import reverse_plan

    class StopAtOutline(Exception):
        pass

    class Capture(_MultiRoundStubRun):
        async def call(self, provider, role, data, *args, **kwargs):
            if role == "reverse_outline":
                assert ("紧凑 JSON" in kwargs["repair_rule"]) == compact
                assert f"恰好返回 {count} 课" in kwargs["repair_rule"]
                raise StopAtOutline
            return await super().call(provider, role, data, *args, **kwargs)

    contract = _reverse_contract()
    contract.lessons = count
    with pytest.raises(StopAtOutline):
        asyncio.run(reverse_plan(Capture(blocking_rounds=0), {}, contract, SimpleNamespace(model_dump=lambda: {}), ""))
