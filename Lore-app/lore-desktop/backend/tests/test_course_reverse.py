from __future__ import annotations

import pytest

from app.course_reverse import (
    ReverseAssessment,
    ReverseError,
    ReverseOutline,
    validate_reverse_outline,
)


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
    return ReverseOutline.model_validate({"lessons": [
        {"n": n, "title": title, "requires": requires, "stage": stage, "assesses": assesses,
         "demo": demo, "practice": practice, "evidence": evidence, "recover": f"回看第 {n} 课示范排查"}
        for n, title, requires, stage, assesses, demo, practice, evidence in rows
    ]})


def test_every_lesson_must_reach_the_final_lesson_through_requires():
    with pytest.raises(ReverseError) as error:
        validate_reverse_outline(_four_lesson_outline([2]), _assessment(), 4)
    assert error.value.code == "outline_requires"
    assert "没有被最后一课" in str(error.value)
    assert "第 3 课" in str(error.value)


def test_full_prerequisite_chain_to_final_lesson_is_accepted():
    validate_reverse_outline(_four_lesson_outline([3]), _assessment(), 4)
    validate_reverse_outline(_four_lesson_outline([1, 2, 3]), _assessment(), 4)
