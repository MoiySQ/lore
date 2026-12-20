"""Grade an answer against explicit criteria and verify cited evidence."""
from __future__ import annotations

import re

from fastapi import HTTPException

from .. import curriculum_store as cs, prompts
from ..common import require_provider
from ..llm import extract_json
from ..model_calling import generate_json
from ..models import GradeRequest

GRADE_SYSTEM_PROMPT = (
    "你是严格的学习作答判分器。判分要点（criteria）是唯一评分标准，参考答案只作背景。"
    "规则："
    "1) evidence 里每条必须逐字引用作答原文中的对应片段（可截取，但必须能在原文里找到），"
    "并说明它对上了哪条判分要点；"
    "2) 在作答里引用不出证据的判分要点，全部放进 missing；"
    "3) 任何判分要点引用不出证据，整体就不能判「通过」；"
    "4) 学生口头声称「懂了/会了」不算证据，只有作答内容本身算；"
    "5) verdict 只能取「通过」（每条要点都有证据）、「部分通过」（部分要点有证据）、"
    "「不通过」（核心要点缺证据）；"
    "6) comment 一句话：差一步怎么过，或通过的理由。"
    '只输出一个 JSON 对象：{"verdict": "通过|部分通过|不通过", "evidence": ["..."], '
    '"missing": ["..."], "comment": "..."}，不要输出其他文字。'
)


def criteria_points(criteria: str) -> list[str]:
    return [part.strip() for part in re.split(r"[\n；;]+", criteria) if part.strip()]


def verify_criteria(data: object, points: list[str], answer: str) -> dict:
    checks = data.get("criteria_checks") if isinstance(data, dict) else None
    by_id = {}
    valid = bool(points) and isinstance(checks, list)
    for item in checks if valid else []:
        if not isinstance(item, dict):
            valid = False
            continue
        key, quote, met = item.get("id"), item.get("quote"), item.get("met")
        if (type(key) is not int or not 1 <= key <= len(points) or key in by_id
                or type(met) is not bool or not isinstance(quote, str)
                or (met and not quote.strip()) or (quote and quote not in answer)):
            valid = False
            continue
        by_id[key] = {"criterion": points[key - 1], "quote": quote, "met": met}
    valid = valid and len(by_id) == len(points)
    validated = [by_id[key] for key in sorted(by_id)]
    missing = [point for key, point in enumerate(points, 1) if not by_id.get(key, {}).get("met")]
    verdict = "不通过" if len(missing) == len(points) else "部分通过" if missing else "通过"
    comment = data.get("comment") if isinstance(data, dict) else ""
    return {"verdict": verdict if valid else "不通过",
            "evidence": [item["quote"] for item in validated if item["met"]],
            "criteria_checks": validated, "missing": missing,
            "comment": comment if valid and isinstance(comment, str) else "",
            "needs_review": not valid}


async def grade_attempt(payload: GradeRequest, *, strict: bool = False) -> dict:
    provider = require_provider()
    question = payload.question.strip()
    criteria = payload.criteria.strip()
    answer = payload.answer.strip()
    if not question or not criteria or not answer:
        raise HTTPException(422, "question、criteria、answer 均不能为空")
    skill_text, missing_skills = prompts.inject("grade")
    if missing_skills:
        raise HTTPException(503, f"技能规范缺失，无法保证判分口径：{'、'.join(missing_skills)}")
    points = criteria_points(criteria)
    strict_prompt = (
        "对照每个编号的评分点，逐项判断学生原文。通过的点必须有逐字、连续的原文引用。"
        "未满足的点用 met=false，quote 可以为空。每个编号恰好报告一次。"
        '只输出 JSON：{"criteria_checks":[{"id":1,"met":true,"quote":"逐字原文"}],"comment":"改进建议"}。'
    )
    numbered = "\n".join(f"{i}. {point}" for i, point in enumerate(points, 1))
    user_lines = [
        f"【题目】{question}",
        f"【判分要点】{numbered if strict else criteria}",
        f"【学生作答】{answer}",
    ]
    if payload.reference_answer and payload.reference_answer.strip():
        user_lines.append(f"【参考答案】（仅背景参考，判分只看判分要点）{payload.reference_answer.strip()}")
    try:
        raw = await generate_json(
            provider,
            [
                {"role": "system", "content": strict_prompt if strict else GRADE_SYSTEM_PROMPT},
                *([{"role": "system", "content": skill_text}] if skill_text else []),
                {"role": "user", "content": "\n".join(user_lines)},
            ],
            role="grading",
            fixture_kind="grade_strict" if strict else "grade",
        )
    except Exception as exc:  # noqa: BLE001 - 上游错误统一转 502，不落盘
        raise HTTPException(502, f"判分请求失败：{type(exc).__name__}: {exc}") from None
    data = extract_json(raw)
    if strict:
        return verify_criteria(data, points, answer)
    if (not isinstance(data, dict) or data.get("verdict") not in cs.VERDICTS
            or not all(isinstance(data.get(key), list) for key in ("evidence", "missing"))):
        raise HTTPException(502, f"判分输出无法解析：{raw[:200]}")
    return {
        "verdict": data["verdict"],
        "evidence": [str(item) for item in data.get("evidence") or []],
        "missing": [str(item) for item in data.get("missing") or []],
        "comment": str(data.get("comment") or ""),
    }
