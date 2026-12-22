"""Bind independently authored assessment evidence to the candidate syllabus."""
from __future__ import annotations

from pydantic import Field, StrictBool, model_validator

from .schemas import Record, Text


class Check(Record):
    key: Text = Field(pattern=r"^[a-z][a-z0-9_-]*$")
    action: Text
    evidence: Text
    final: StrictBool


class AssessmentDraft(Record):
    task: Text
    evidence: Text
    failure: Text
    checks: list[Check] = Field(min_length=1)

    @model_validator(mode="after")
    def _distinct_evidence(self):
        if len({c.key for c in self.checks}) != len(self.checks):
            raise ValueError("验收标识必须唯一")
        if not any(c.final for c in self.checks):
            raise ValueError("缺少可验证的最终交付")
        return self


def bind_assessment(spec: dict, rows: list[dict]) -> dict:
    """One evidence owner per check. Preparatory lessons link via prerequisites.

    Preserve the assessor's action order. A conflict with the teaching graph
    must surface in the reverse audit, never be sorted away.
    """
    draft = AssessmentDraft.model_validate(spec)
    if not rows:
        raise ValueError("课程必须至少包含一课")
    owners, lessons = {}, []
    last_capability = f"cap.{len(rows)}"
    final_keys = {check.key for check in draft.checks if check.final}
    keys = {check.key for check in draft.checks}
    for n, row in enumerate(rows, 1):
        if type(row.get("n")) is not int or row["n"] != n or not isinstance(row.get("assesses"), list):
            raise ValueError(f"第{n}课缺少正确课号或 assesses 数组")
        for key in row["assesses"]:
            if not isinstance(key, str) or key not in keys:
                raise ValueError(f"第{n}课引用未知验收项 {key}")
            if key in final_keys and n != len(rows):
                raise ValueError(
                    f"最终验收项 {key} 必须绑定最后一课 cap.{len(rows)}，不能在第{n}课提前完成"
                )
            if key in owners:
                raise ValueError(f"验收项 {key} 同时绑定 {owners[key]} 和第{n}课，选择能独立完成的一课")
            owners[key] = f"cap.{n}"
        lesson = row.copy()
        lesson["covers"] = ["requirement." + key for key in lesson.pop("assesses")]
        lessons.append(lesson)
    if keys - owners.keys():
        raise ValueError(f"缺少验收项对应的独立任务 {sorted(keys - owners.keys())}")
    if not final_keys.intersection(owners):
        raise ValueError("最终验收项没有绑定课程")
    if not final_keys.issubset({key for key, owner in owners.items() if owner == last_capability}):
        raise ValueError(f"最终验收项必须全部绑定最后一课 {last_capability}")
    requirements, steps, targets = [], [], []
    for check in draft.checks:
        rid = "requirement." + check.key
        owner = owners[check.key]
        requirements.append(dict(id=rid, action=check.action, evidence=check.evidence))
        steps.append(dict(id="step." + check.key, action=check.action, evidence=check.evidence,
                          capability=owner, covers=[rid]))
        if check.final and owner not in targets:
            targets.append(owner)
    return dict(draft.model_dump(exclude={"checks"}), assessment_requirements=requirements,
                assessment_steps=steps, final_capabilities=targets, lessons=lessons)
