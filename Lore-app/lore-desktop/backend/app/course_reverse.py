"""Reverse-designed course planning backed by the standalone LCE engine.

The engine starts from the final deliverable and assessment actions, derives
one observable capability per lesson, validates prerequisites and assessment
binding deterministically, and only then projects the accepted plan onto Lore
``CourseFacts``.  Model output never goes straight into course facts: every
plan must pass the engine's reverse audit, structural validation and teaching
simulation first.
"""
from __future__ import annotations

import json
import re
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from . import lce_adapter


class ReverseError(ValueError):
    """A repairable reverse-design problem with a stable code."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


def _key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "-", str(value or "").strip().lower()).strip("-")


class ReverseCheck(BaseModel):
    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=40)
    action: str = Field(min_length=2, max_length=400)
    evidence: str = Field(min_length=2, max_length=500)
    final: bool = False

    @field_validator("key")
    @classmethod
    def _key_format(cls, value: str) -> str:
        value = _key(value)
        if not re.fullmatch(r"[a-z][a-z0-9_-]*", value):
            raise ValueError("验收项 key 必须是以小写字母开头的英文、数字或短横线")
        return value

    @field_validator("action", "evidence")
    @classmethod
    def _stripped(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("验收动作与证据不能为空")
        return value


class ReverseAssessment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    task: str = Field(min_length=10, max_length=1400)
    evidence: str = Field(min_length=2, max_length=1400)
    failure: str = Field(min_length=2, max_length=1400)
    checks: list[ReverseCheck] = Field(default_factory=list)

    @model_validator(mode="after")
    def _checks(self):
        if not 3 <= len(self.checks) <= 7:
            raise ValueError(f"结课实作必须包含 3 至 7 项 checks（当前 {len(self.checks)} 项）")
        keys = [item.key for item in self.checks]
        if len(set(keys)) != len(keys):
            raise ValueError("验收项 key 必须唯一")
        finals = [item.final for item in self.checks]
        if finals.count(True) != 1 or not finals[-1]:
            raise ValueError("checks 按实际操作顺序排列，只有最后一项可以且必须 final=true")
        return self


class ReverseLesson(BaseModel):
    model_config = ConfigDict(extra="forbid")
    n: int = Field(ge=1, le=120)
    title: str = Field(min_length=2, max_length=80)
    requires: list[int] = Field(default_factory=list, max_length=12)
    stage: str = Field(min_length=1, max_length=80)
    demo: str = Field(min_length=4, max_length=1600)
    practice: str = Field(min_length=4, max_length=1600)
    evidence: str = Field(min_length=2, max_length=800)
    recover: str = Field(default="", max_length=1600)
    assesses: list[str] = Field(default_factory=list, max_length=8)
    terms: list[str] = Field(default_factory=list, max_length=8)
    environment: str = ""

    @field_validator("title", "stage", "demo", "practice", "evidence")
    @classmethod
    def _stripped(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("课名、阶段、示范、练习与证据不能为空")
        return value

    @field_validator("assesses")
    @classmethod
    def _assesses(cls, value: list[str]) -> list[str]:
        keys = [_key(item) for item in value if str(item).strip()]
        if len(set(keys)) != len(keys):
            raise ValueError("同一课 assesses 中有重复验收项")
        return keys

    @field_validator("terms", mode="before")
    @classmethod
    def _terms(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            value = [part for part in re.split(r"[,，、;；\s]+", value) if part.strip()]
        if value is None:
            return []
        if not isinstance(value, (list, tuple)):
            return value
        keys: list[str] = []
        for item in value:
            raw = item.get("key") if isinstance(item, dict) else item
            key = _key(raw)
            if key and key not in keys:
                keys.append(key)
        return keys

    @field_validator("environment", mode="before")
    @classmethod
    def _environment(cls, value: Any) -> str:
        if isinstance(value, dict):
            value = value.get("key") or value.get("id") or value.get("environment") or ""
        return _key(value)


ENVIRONMENT_KINDS = ("web_lab", "python_runtime", "node_runtime", "data_workspace", "generic")
_ENV_KIND_ALIASES = {
    "python": "python_runtime", "python_runtime": "python_runtime", "python3": "python_runtime",
    "node": "node_runtime", "node_runtime": "node_runtime", "javascript": "node_runtime",
    "web": "web_lab", "web_lab": "web_lab", "browser": "web_lab",
    "data": "data_workspace", "data_workspace": "data_workspace", "dataset": "data_workspace",
    "generic": "generic", "local": "generic", "shell": "generic", "terminal": "generic",
    "workspace": "generic",
}


def _slug(value: Any, label: str) -> str:
    key = _key(value)
    if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", key):
        raise ValueError(f"{label} 必须是以小写字母开头的英文、数字或短横线")
    return key


def _step_list(value: Any) -> Any:
    if value is None:
        return []
    if isinstance(value, str):
        return [part.strip() for part in re.split(r"\r?\n+", value) if part.strip()]
    if isinstance(value, (list, tuple)):
        return [str(item).strip() for item in value if str(item or "").strip()]
    return value


class ReverseTerm(BaseModel):
    """A core term the learner must understand before using it in practice."""

    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=40)
    term: str = Field(min_length=2, max_length=80)
    aliases: list[str] = Field(default_factory=list, max_length=8)
    meaning: str = Field(min_length=4, max_length=600)
    purpose: str = Field(min_length=4, max_length=600)
    example: str = Field(default="", max_length=800)
    misconception: str = Field(default="", max_length=800)

    @field_validator("key", mode="before")
    @classmethod
    def _key_format(cls, value: Any) -> str:
        return _slug(value, "术语 key")

    @field_validator("term", "meaning", "purpose", "example", "misconception", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("aliases", mode="before")
    @classmethod
    def _aliases(cls, value: Any) -> list[str]:
        if isinstance(value, str):
            value = [part for part in re.split(r"[,，、;；/\n]+", value) if part.strip()]
        if value is None:
            return []
        if not isinstance(value, (list, tuple)):
            return value
        seen: set[str] = set()
        out: list[str] = []
        for item in value:
            text = str(item or "").strip()
            if text and text.casefold() not in seen:
                seen.add(text.casefold())
                out.append(text[:80])
        return out


class ReverseEnvironment(BaseModel):
    """Declarative local practice environment required by at least one lesson."""

    model_config = ConfigDict(extra="forbid")
    key: str = Field(min_length=1, max_length=40)
    name: str = Field(min_length=2, max_length=80)
    kind: str = "generic"
    purpose: str = Field(min_length=4, max_length=600)
    setup: list[str] = Field(min_length=1, max_length=12)
    verify: list[str] = Field(min_length=1, max_length=12)
    cleanup: list[str] = Field(default_factory=list, max_length=12)
    recover: list[str] = Field(default_factory=list, max_length=12)

    @field_validator("key", mode="before")
    @classmethod
    def _key_format(cls, value: Any) -> str:
        return _slug(value, "环境 key")

    @field_validator("kind", mode="before")
    @classmethod
    def _kind(cls, value: Any) -> str:
        raw = str(value or "generic").strip().lower().replace("-", "_").replace(" ", "_")
        if raw not in _ENV_KIND_ALIASES:
            raise ValueError("环境 kind 只支持：" + "、".join(ENVIRONMENT_KINDS))
        return _ENV_KIND_ALIASES[raw]

    @field_validator("name", "purpose", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return str(value or "").strip()

    @field_validator("setup", "verify", "cleanup", "recover", mode="before")
    @classmethod
    def _steps(cls, value: Any) -> Any:
        return _step_list(value)


class ReverseFinding(BaseModel):
    model_config = ConfigDict(extra="forbid")
    severity: Literal["blocking", "minor"]
    category: Literal["requirements", "prerequisites", "terms", "environment", "assessment", "stage", "load"]
    evidence: str = Field(min_length=2, max_length=400)
    suggestion: str = Field(min_length=2, max_length=400)
    lessons: list[int] = Field(default_factory=list, max_length=12)

    @field_validator("evidence", "suggestion", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return str(value or "").strip()


class ReverseReview(BaseModel):
    """Independent review of an outline before it is compiled into facts."""

    model_config = ConfigDict(extra="forbid")
    findings: list[ReverseFinding] = Field(default_factory=list, max_length=16)


def coerce_reverse_review_payload(value: Any) -> Any:
    if isinstance(value, list):
        value = {"findings": value}
    if not isinstance(value, dict):
        return value
    findings = value.get("findings")
    if findings is None:
        return {**value, "findings": []}
    if isinstance(findings, dict):
        findings = [findings]
    if not isinstance(findings, list):
        return value
    cleaned = []
    for item in findings:
        if not isinstance(item, dict):
            cleaned.append(item)
            continue
        row = dict(item)
        lessons = row.get("lessons")
        if isinstance(lessons, (int, str)) and not isinstance(lessons, bool):
            row["lessons"] = [lessons]
        for key in ("severity", "category"):
            if isinstance(row.get(key), str):
                row[key] = row[key].strip().lower()
        cleaned.append(row)
    return {**value, "findings": cleaned}


class ReverseOutline(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lessons: list[ReverseLesson] = Field(min_length=1, max_length=120)
    terms: list[ReverseTerm] = Field(default_factory=list, max_length=120)
    environments: list[ReverseEnvironment] = Field(default_factory=list, max_length=24)


def coerce_reverse_assessment_payload(payload: Any) -> Any:
    """Normalize common shape drift before strict validation; never invent checks."""
    if not isinstance(payload, dict):
        return payload
    raw = payload.get("assessment") if isinstance(payload.get("assessment"), dict) else payload
    checks = raw.get("checks")
    if isinstance(checks, dict):
        checks = list(checks.values())
    if checks is None and isinstance(payload.get("checks"), list):
        checks = payload["checks"]
    data: dict[str, Any] = {
        "task": raw.get("task") if isinstance(raw.get("task"), str) else "",
        "evidence": raw.get("evidence") if isinstance(raw.get("evidence"), str) else "",
        "failure": raw.get("failure") if isinstance(raw.get("failure"), str) else "",
        "checks": [],
    }
    for item in checks or []:
        if not isinstance(item, dict):
            continue
        final = item.get("final")
        if isinstance(final, str):
            final = final.strip().lower() in {"true", "yes", "1", "是"}
        data["checks"].append({
            "key": _key(item.get("key", "")),
            "action": str(item.get("action") or "").strip(),
            "evidence": str(item.get("evidence") or "").strip(),
            "final": bool(final),
        })
    return data


def coerce_reverse_outline_payload(payload: Any) -> Any:
    """Normalize common shape drift before strict validation; never invent lessons."""
    if not isinstance(payload, dict):
        return payload
    raw = payload.get("outline") if isinstance(payload.get("outline"), dict) else payload
    lessons = raw.get("lessons")
    if isinstance(lessons, dict):
        lessons = list(lessons.values())
    if not isinstance(lessons, list):
        return payload
    declared_terms = raw.get("terms") or raw.get("glossary") or []
    if isinstance(declared_terms, dict):
        declared_terms = [
            dict(value, key=value.get("key") or value.get("term") or name) if isinstance(value, dict)
            else {"key": name, "term": name, "meaning": str(value), "purpose": str(value)}
            for name, value in declared_terms.items()
        ]
    if not isinstance(declared_terms, list):
        declared_terms = []
    terms: list[dict[str, Any]] = []
    term_lookup: dict[str, str] = {}
    for index, item in enumerate(declared_terms, 1):
        if not isinstance(item, dict):
            continue
        name = str(item.get("term") or item.get("name") or item.get("title") or "").strip()
        raw_key = str(item.get("key") or item.get("id") or name).strip()
        key = _key(raw_key)
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", key):
            key = f"term-{index}"
        aliases = item.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [part for part in re.split(r"[,，、;；/\n]+", aliases) if part.strip()]
        if not isinstance(aliases, list):
            aliases = []
        terms.append({
            "key": key,
            "term": name or raw_key,
            "aliases": [str(alias).strip() for alias in aliases if str(alias or "").strip()],
            "meaning": str(item.get("meaning") or item.get("definition") or item.get("explanation") or "").strip(),
            "purpose": str(item.get("purpose") or item.get("why") or item.get("role") or item.get("usage") or "").strip(),
            "example": str(item.get("example") or "").strip(),
            "misconception": str(item.get("misconception") or item.get("misunderstanding") or "").strip(),
        })
        for candidate in (name, raw_key, *aliases):
            text = str(candidate or "").strip()
            if text:
                term_lookup.setdefault(text.casefold(), key)
                term_lookup.setdefault(_key(text), key)

    declared_envs = raw.get("environments") or raw.get("environment_requirements") or []
    if isinstance(declared_envs, dict):
        declared_envs = [
            dict(value, key=value.get("key") or value.get("id") or name) if isinstance(value, dict)
            else {"key": name, "name": name, "purpose": str(value)}
            for name, value in declared_envs.items()
        ]
    if not isinstance(declared_envs, list):
        declared_envs = []
    environments: list[dict[str, Any]] = []
    env_lookup: dict[str, str] = {}
    for index, item in enumerate(declared_envs, 1):
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or item.get("title") or item.get("key") or "").strip()
        raw_key = str(item.get("key") or item.get("id") or name).strip()
        key = _key(raw_key)
        if not re.fullmatch(r"[a-z][a-z0-9-]{0,39}", key):
            key = f"env-{index}"
        env_lookup.setdefault(name.casefold(), key)
        env_lookup.setdefault(raw_key.casefold(), key)
        env_lookup.setdefault(_key(name), key)
        env_lookup.setdefault(_key(raw_key), key)
        environments.append({
            "key": key,
            "name": name or raw_key,
            "kind": item.get("kind") or "generic",
            "purpose": str(item.get("purpose") or item.get("why") or "").strip(),
            "setup": _step_list(item.get("setup") or item.get("install") or item.get("steps")),
            "verify": _step_list(item.get("verify") or item.get("check") or item.get("checks")),
            "cleanup": _step_list(item.get("cleanup")),
            "recover": _step_list(item.get("recover") or item.get("recovery")),
        })
    normalized: list[dict[str, Any]] = []
    for position, lesson in enumerate(lessons, 1):
        if not isinstance(lesson, dict):
            normalized.append(lesson)
            continue
        number = lesson.get("n", lesson.get("index", lesson.get("number", position)))
        if isinstance(number, str) and re.fullmatch(r"\s*\d+\s*", number):
            number = int(number)
        requires = lesson.get("requires") or []
        if isinstance(requires, str):
            requires = [int(item) for item in re.findall(r"-?\d+", requires)]
        elif isinstance(requires, list):
            converted: list[Any] = []
            for item in requires:
                if isinstance(item, bool):
                    continue
                if isinstance(item, int):
                    converted.append(item)
                elif isinstance(item, str) and re.fullmatch(r"\s*-?\d+\s*", item):
                    converted.append(int(item))
                elif isinstance(item, dict) and str(item.get("n", "")).strip().isdigit():
                    converted.append(int(item["n"]))
            requires = converted
        else:
            requires = []
        assesses = lesson.get("assesses") or []
        if isinstance(assesses, str):
            assesses = [item for item in re.split(r"[,，、;；\s]+", assesses) if item.strip()]
        elif isinstance(assesses, list):
            keys: list[str] = []
            for item in assesses:
                if isinstance(item, str):
                    keys.append(_key(item))
                elif isinstance(item, dict) and item.get("key"):
                    keys.append(_key(item.get("key")))
            assesses = keys
        else:
            assesses = []
        lesson_terms = lesson.get("terms") or lesson.get("key_terms") or lesson.get("terminology") or []
        if isinstance(lesson_terms, str):
            lesson_terms = [part for part in re.split(r"[,，、;；\s]+", lesson_terms) if part.strip()]
        elif isinstance(lesson_terms, list):
            mapped: list[str] = []
            for item in lesson_terms:
                raw_term = item.get("key") or item.get("term") or item.get("name") if isinstance(item, dict) else item
                text = str(raw_term or "").strip()
                if not text:
                    continue
                key = term_lookup.get(text.casefold()) or term_lookup.get(_key(text)) or _key(text)
                if key and key not in mapped:
                    mapped.append(key)
            lesson_terms = mapped
        else:
            lesson_terms = []
        environment = lesson.get("environment") or lesson.get("env") or ""
        if isinstance(environment, dict):
            environment = environment.get("key") or environment.get("id") or environment.get("name") or ""
        environment_text = str(environment or "").strip()
        if environment_text:
            environment_text = (
                env_lookup.get(environment_text.casefold())
                or env_lookup.get(_key(environment_text))
                or _key(environment_text)
                or environment_text
            )
        normalized.append({
            "n": number,
            "title": str(lesson.get("title") or "").strip(),
            "requires": requires,
            "stage": str(lesson.get("stage") or "").strip(),
            "demo": str(lesson.get("demo") or "").strip(),
            "practice": str(lesson.get("practice") or "").strip(),
            "evidence": str(lesson.get("evidence") or "").strip(),
            "recover": str(lesson.get("recover") or "").strip(),
            "assesses": assesses,
            "terms": lesson_terms,
            "environment": environment_text,
        })
    return {"lessons": normalized, "terms": terms, "environments": environments}


def validate_reverse_assessment(assessment: ReverseAssessment) -> None:
    """Semantic checks beyond schema shape for the final performance task."""
    actions = [item.action for item in assessment.checks]
    if len(set(actions)) != len(actions):
        raise ReverseError("assess_checks", "各个 checks 的 action 必须互不重复，分别对应不同的验收动作")
    if assessment.task.strip() == assessment.evidence.strip():
        raise ReverseError("assess_evidence", "task 是交付任务，evidence 是核对标准，两者不能相同")
    for item in assessment.checks:
        if item.action.strip() == item.evidence.strip():
            raise ReverseError("assess_checks", f"验收项 {item.key} 的 action 与 evidence 不能相同")


def validate_reverse_outline(outline: ReverseOutline, assessment: ReverseAssessment, lessons: int) -> None:
    """Deterministic reverse audit: one capability per lesson, honest binding."""
    if len(outline.lessons) != lessons:
        raise ReverseError("outline_count", f"必须恰好 {lessons} 课，实际返回 {len(outline.lessons)} 课")
    expected = {item.key: item for item in assessment.checks}
    owners: dict[str, int] = {}
    titles: list[str] = []
    for position, lesson in enumerate(outline.lessons, 1):
        if lesson.n != position:
            raise ReverseError("outline_n", f"第 {position} 个课时的 n 必须是 {position}，课时序号必须从 1 连续递增")
        for required in lesson.requires:
            if required < 1 or required >= position:
                raise ReverseError("outline_requires", f"第 {position} 课 requires 只能引用更早的课号 1 到 {position - 1}，不能引用第 {required} 课")
        if len(set(lesson.requires)) != len(lesson.requires):
            raise ReverseError("outline_requires", f"第 {position} 课 requires 有重复课号")
        if any(required == position for required in lesson.requires):
            raise ReverseError("outline_requires", f"第 {position} 课不能依赖自己")
        titles.append(lesson.title)
        for key in lesson.assesses:
            if key not in expected:
                raise ReverseError("outline_assesses", f"第 {position} 课 assesses 引用了不存在的验收项 {key}，可用：{'、'.join(expected)}")
            if key in owners:
                raise ReverseError("outline_assesses", f"验收项 {key} 被第 {owners[key]} 课和第 {position} 课重复绑定；每个验收项全课只能绑定一次")
            owners[key] = position
    missing = [key for key in expected if key not in owners]
    if missing:
        raise ReverseError("outline_assesses", f"以下验收项没有绑定到任何课时：{'、'.join(missing)}；每个验收项必须由教会它的那一课绑定")
    finals = [item.key for item in assessment.checks if item.final]
    for key in finals:
        if owners[key] != lessons:
            raise ReverseError("outline_final", f"最终综合验收 {key} 必须绑定最后一课（第 {lessons} 课），当前绑定第 {owners[key]} 课")
    duplicates = sorted({title for title in titles if titles.count(title) > 1})
    if duplicates:
        raise ReverseError("outline_titles", "课名必须互不重复，以下课名重复：" + "、".join(duplicates[:5]))
    for position, lesson in enumerate(outline.lessons, 1):
        if not lesson.stage:
            raise ReverseError("outline_stage", f"第 {position} 课缺少阶段 stage")
        if lesson.evidence == lesson.demo or lesson.practice == lesson.demo:
            raise ReverseError("outline_practice", f"第 {position} 课的 demo、practice 与 evidence 必须是各自独立的内容")
    # Lore's curriculum gate requires every milestone after the first to carry
    # forward at least one capability taught in the immediately preceding one.
    # Catch a broken stage boundary here so the model can repair the outline
    # instead of the plan failing later at publication quality checks.
    previous_stage = ""
    stage_numbers: list[int] = []
    finished_stages: set[str] = set()
    for position, lesson in enumerate(outline.lessons, 1):
        if lesson.stage == previous_stage:
            stage_numbers.append(position)
            continue
        if previous_stage:
            if lesson.stage in finished_stages:
                raise ReverseError(
                    "outline_stage",
                    f"第 {position} 课的阶段「{lesson.stage}」已在前面结束，阶段不能中断后重新出现；"
                    f"同一阶段的课时必须连续排列（阶段「{previous_stage}」从第 {stage_numbers[0]} 课开始），"
                    "请调整课序或把后续课时并入相邻阶段。",
                )
            finished_stages.add(previous_stage)
            if not set(lesson.requires).intersection(stage_numbers):
                raise ReverseError(
                    "outline_stage",
                    f"第 {position} 课是阶段「{lesson.stage}」的第一课，requires 必须包含上一阶段"
                    f"（第 {stage_numbers[0]}–{stage_numbers[-1]} 课，阶段「{previous_stage}」）中至少一课，"
                    f"以承接上一阶段教授的能力（例如 {stage_numbers[-1]}）",
                )
        stage_numbers = [position]
        previous_stage = lesson.stage
    # The engine derives its dependency closure from the final assessment
    # targets (the lessons owning final checks, i.e. the last lesson). Any
    # lesson outside that closure would be silently dropped, so every lesson
    # must lie on a ``requires`` path leading to the last lesson.
    by_number = {lesson.n: lesson for lesson in outline.lessons}
    reachable: set[int] = set()
    pending = [lessons]
    while pending:
        number = pending.pop()
        for required in by_number[number].requires:
            if required not in reachable:
                reachable.add(required)
                pending.append(required)
    floating = [number for number in range(1, lessons) if number not in reachable]
    if floating:
        labels = "、".join(f"第 {number} 课" for number in floating[:8])
        raise ReverseError(
            "outline_requires",
            f"以下课时没有被最后一课（第 {lessons} 课）通过 requires 链依赖，最终验收无法覆盖它们：{labels}；"
            f"请调整 requires，让后续课时逐步把这些课纳入前置链（例如让第 N 课 requires 包含第 N-1 课，"
            f"或让后续课直接 requires 这些课），使每课都沿 requires 链通向第 {lessons} 课。",
        )
    term_keys = [term.key for term in outline.terms]
    if len(set(term_keys)) != len(term_keys):
        raise ReverseError("outline_terms", "terms 中的术语 key 必须唯一")
    if not outline.terms:
        raise ReverseError(
            "outline_terms",
            "必须在 terms 中声明本课程的核心术语（至少 1 个，每项含 key、term、meaning、purpose、example）；"
            "并在首次讲解该术语的课时 terms 中列出对应 key",
        )
    seen_term_names: set[str] = set()
    for term in outline.terms:
        name = term.term.strip().casefold()
        if name in seen_term_names:
            raise ReverseError("outline_terms", f"术语「{term.term}」在 terms 中重复声明")
        seen_term_names.add(name)
        if not term.meaning.strip() or not term.purpose.strip():
            raise ReverseError("outline_terms", f"术语 {term.key} 必须给出 meaning（是什么）与 purpose（为什么学/用来做什么）")
    env_keys = [env.key for env in outline.environments]
    if len(set(env_keys)) != len(env_keys):
        raise ReverseError("outline_environment", "environments 中的环境 key 必须唯一")
    if not outline.environments:
        raise ReverseError(
            "outline_environment",
            "必须在 environments 中声明至少 1 个本课程实践环境（key、name、kind、purpose、setup 步骤、verify 步骤）；"
            f"kind 只允许：{'、'.join(ENVIRONMENT_KINDS)}；并在使用它的课时填写 environment 为环境 key",
        )
    env_map = {env.key: env for env in outline.environments}
    term_map = {term.key: term for term in outline.terms}
    used_terms: set[str] = set()
    used_envs: set[str] = set()
    for position, lesson in enumerate(outline.lessons, 1):
        for key in lesson.terms:
            if key not in term_map:
                raise ReverseError(
                    "outline_terms",
                    f"第 {position} 课 terms 引用了未声明的术语 {key}；可用术语 key：{'、'.join(term_map)}",
                )
            used_terms.add(key)
        if not lesson.environment:
            raise ReverseError(
                "outline_environment",
                f"第 {position} 课必须指定 environment（环境 key）；可用环境 key：{'、'.join(env_map)}",
            )
        if lesson.environment not in env_map:
            raise ReverseError(
                "outline_environment",
                f"第 {position} 课 environment 引用了未声明的环境 {lesson.environment}；可用环境 key：{'、'.join(env_map)}",
            )
        used_envs.add(lesson.environment)
    missing_terms = [term.key for term in outline.terms if term.key not in used_terms]
    if missing_terms:
        raise ReverseError(
            "outline_terms",
            f"以下术语没有安排在任何课时的 terms 中首次讲解：{'、'.join(missing_terms)}；"
            "每个声明的术语都必须在其首次讲解的课时 terms 中列出（同一术语只需在首次出现时列出即可）",
        )
    missing_envs = [env.key for env in outline.environments if env.key not in used_envs]
    if missing_envs:
        raise ReverseError(
            "outline_environment",
            f"以下环境没有被任何课时使用：{'、'.join(missing_envs)}；请让至少一课 environment 指向它或移除多余环境",
        )


def _evidence_strings(value: Any) -> list[str]:
    strings: list[str] = []
    if isinstance(value, str):
        strings.append(value)
    elif isinstance(value, dict):
        for item in value.values():
            strings.extend(_evidence_strings(item))
    elif isinstance(value, (list, tuple)):
        for item in value:
            strings.extend(_evidence_strings(item))
    return strings


def validate_reverse_review(
    review: ReverseReview,
    outline: ReverseOutline,
    assessment: ReverseAssessment,
    contract: Any,
) -> None:
    """Blocking findings must quote real text from the outline, assessment or contract."""
    corpus_parts: list[str] = []
    corpus_parts.extend(_evidence_strings(outline.model_dump()))
    corpus_parts.extend(_evidence_strings(assessment.model_dump()))
    contract_dump = contract.model_dump() if hasattr(contract, "model_dump") else contract
    corpus_parts.extend(_evidence_strings(contract_dump))
    # Models read the three objects as JSON and often quote a serialized
    # fragment (for example ``level":"零基础``). Such a quote is verbatim real
    # content; accept it in both compact and spaced JSON forms while still
    # rejecting fabricated text.
    for dump in (outline.model_dump(), assessment.model_dump(), contract_dump):
        if not isinstance(dump, (dict, list)):
            continue
        corpus_parts.append(json.dumps(dump, ensure_ascii=False, separators=(",", ":"), sort_keys=True))
        corpus_parts.append(json.dumps(dump, ensure_ascii=False, separators=(", ", ": "), sort_keys=True))
    corpus = "\n".join(corpus_parts)
    for finding in review.findings:
        if finding.severity != "blocking":
            continue
        if len(finding.evidence.strip()) < 4 or finding.evidence.strip() not in corpus:
            raise ValueError(
                f"blocking 发现的 evidence 必须逐字引用 outline、assessment 或 contract 中真实存在的原文"
                f"（当前引用未找到：{finding.evidence[:60]}）"
            )
        if finding.suggestion.strip() == finding.evidence.strip():
            raise ValueError("blocking 发现的 suggestion 必须给出具体的修改方向，不能复述 evidence")


def compile_reverse(
    assessment: ReverseAssessment,
    outline: ReverseOutline,
    contract: Any,
    *,
    lessons: int | None = None,
) -> dict[str, Any]:
    """Bind assessment checks to lessons and compile a validated LCE plan.

    Returns ``{"plan": plan_dict, "report": evaluation_dict}``.  Raises
    :class:`ReverseError` when the engine's reverse audit or evaluation fails.
    """
    total = int(lessons or getattr(contract, "lessons", None) or len(outline.lessons))
    validate_reverse_assessment(assessment)
    validate_reverse_outline(outline, assessment, total)
    owner = {key: lesson.n for lesson in outline.lessons for key in lesson.assesses}
    requirements = [
        {"id": f"requirement.{item.key}", "action": item.action, "evidence": item.evidence}
        for item in assessment.checks
    ]
    ordered_checks = sorted(assessment.checks, key=lambda item: (owner[item.key], assessment.checks.index(item)))
    steps = [
        {
            "id": f"step.{item.key}",
            "action": item.action,
            "evidence": item.evidence,
            "capability": f"cap.{owner[item.key]}",
            "covers": [f"requirement.{item.key}"],
        }
        for item in ordered_checks
    ]
    minutes = int(getattr(contract, "minutes_per_lesson", 40) or 40)
    first_use: dict[str, int] = {}
    for lesson in outline.lessons:
        for key in lesson.terms:
            first_use.setdefault(key, lesson.n)
    first_env: dict[str, int] = {}
    for lesson in outline.lessons:
        first_env.setdefault(lesson.environment, lesson.n)
    capabilities = []
    for lesson in outline.lessons:
        capabilities.append({
            "id": f"cap.{lesson.n}",
            "title": lesson.title,
            "requires": [f"cap.{required}" for required in sorted(lesson.requires)],
            "covers": [f"requirement.{key}" for key in lesson.assesses],
            "milestone": lesson.stage,
            "demo": lesson.demo,
            "practice": lesson.practice,
            "evidence": lesson.evidence,
            "recover": lesson.recover or "回看本课示范，定位第一个与预期不一致的步骤，修正后重新完成本课实操。",
            "minutes": minutes,
            "terminology": [f"term.{key}" for key in lesson.terms],
            "environment": f"env.{lesson.environment}",
        })
    terms = [
        {
            "id": f"term.{term.key}",
            "title": term.term,
            "requires": [],
            "at": f"cap.{first_use[term.key]}",
            "meaning": term.meaning,
            "purpose": term.purpose,
            "example": term.example or f"在完成「{term.term}」相关任务时按本课示范使用它。",
            "misconception": term.misconception or "只记住了术语名称，却说不清它解决什么问题、何时使用。",
            "aliases": list(term.aliases),
        }
        for term in outline.terms
    ]
    environments = [
        {
            "id": f"env.{env.key}",
            "name": env.name,
            "kind": env.kind,
            "at": f"cap.{first_env[env.key]}",
            "purpose": env.purpose,
            "owner": "学习者本地",
            "directory": "课程工作区",
            "setup": "\n".join(env.setup),
            "run": "按当前课时步骤在本地环境中运行练习",
            "verify": "\n".join(env.verify),
            "cleanup": "\n".join(env.cleanup) or "结束后停止正在运行的进程并关闭编辑器，保留练习文件供复盘。",
            "recover": "\n".join(env.recover) or "重新执行 setup 步骤，并核对 verify 步骤是否通过。",
            "status": "unverified",
        }
        for env in outline.environments
    ]
    request = {
        "goal": getattr(contract, "deliverable", "") or getattr(contract, "subject", "课程目标"),
        "learner": {"background": "；".join(getattr(contract, "known", []) or []) or getattr(contract, "level", "入门"), "skills": {}},
        "lessons": total,
        "session_minutes": minutes,
        "minutes": total * minutes,
        "sequence": [f"cap.{index}" for index in range(1, total + 1)],
        "assessment": {
            "task": assessment.task,
            "evidence": assessment.evidence,
            "failure": assessment.failure,
            "targets": [f"cap.{owner[item.key]}" for item in assessment.checks if item.final],
            "requirements": requirements,
            "steps": steps,
        },
        "capabilities": capabilities,
        "terms": terms,
        "environments": environments,
    }
    plan = lce_adapter.design_curriculum(request)
    report = lce_adapter.validate_curriculum(plan)
    if not report.get("passed"):
        codes = "、".join(dict.fromkeys(str(item.get("code")) for item in report.get("findings", [])))
        details = "；".join(dict.fromkeys(
            str(item.get("detail")) for item in report.get("findings", []) if item.get("detail")
        ))
        raise ReverseError(
            "engine_reject",
            f"反推引擎校验未通过：{codes or '未知问题'}" + (f"（{details[:600]}）" if details else ""),
        )
    return {"plan": plan, "request": request, "report": report}


def build_facts(
    compiled: dict[str, Any],
    contract: Any,
    *,
    domain: Any = None,
    research_hash: str = "",
    route: str = "反推引擎",
) -> Any:
    """Project a compiled LCE plan onto Lore ``CourseFacts`` with the user's contract."""
    facts = lce_adapter.facts_from_plan(
        compiled["plan"],
        subject=contract.subject,
        level=contract.level,
        route=route,
        contract=contract,
        domain=domain,
        research_hash=research_hash,
    )
    return facts


async def reverse_plan(
    run,
    provider,
    contract: Any,
    domain: Any,
    research_hash: str,
    research_context: dict[str, Any] | None = None,
    update=None,
    emit=None,
) -> Any:
    """Ask the model for assessment + roadmap, then deterministically validate and project."""
    update = update or (lambda *_args, **_kwargs: None)
    research_context = research_context or {}

    async def emit_event(**payload: Any) -> None:
        if emit is not None:
            result = emit(**payload)
            if hasattr(result, "__await__"):
                await result

    review_rounds = 5
    # A reverse plan can spend up to `review_rounds` rounds of (outline + review),
    # and each round carries the whole outline in its prompt. Seed the run budget
    # from the lesson count before the first call; the default 120k prompt-token
    # cap was hit mid-review on a 30-lesson course.
    if hasattr(run, "planning_budget"):
        run.planning_budget(review_rounds, int(contract.lessons or 0))

    async def call_role(role: str, data: dict[str, Any], schema, validate, repair_rule: str):
        from . import course_runtime as runtime_module

        await emit_event(type="role_start", role=role, name={
            "reverse_assess": "结课实作", "reverse_outline": "反推大纲", "reverse_review": "独立审校",
        }.get(role, role))
        try:
            return await run.call(
                provider,
                role,
                data,
                schema,
                validate,
                max_repair_attempts=2,
                repair_rule=repair_rule,
                stop_on_duplicate_failure=True,
            )
        finally:
            await emit_event(type="role_end", role=role)

    def validate_assessment(value: ReverseAssessment) -> None:
        validate_reverse_assessment(value)

    await emit_event(stage="出题", status="start", message="从结课实作与验收证据反推能力起点")
    update("反推结课实作与验收证据")
    assessment_data: dict[str, Any] = {
        "goal": contract.deliverable,
        "contract": contract.model_dump(),
        "domain": domain.model_dump() if hasattr(domain, "model_dump") else domain,
        "lessons": contract.lessons,
        "knowledge_hash": research_hash,
        "research": research_context,
    }
    assessment_rule = (
        "按 schema 返回 task、evidence、failure 与 3 至 7 项 checks；"
        "checks 按实际操作顺序排列，key 唯一，只有最后一项 final=true；"
        "验收动作必须可观察、可由材料核对，覆盖学习契约的必备要求与关键边界，不新增未提供环境。"
        "若输入包含 review_feedback，只针对其中与 assessment 相关的审校意见修订 assessment，"
        "保持最终交付目标与契约一致、不删减验收项，输出完整的新 assessment。"
    )
    stage_task = await call_role(
        "reverse_assess",
        assessment_data,
        ReverseAssessment,
        validate_assessment,
        assessment_rule,
    )
    await emit_event(stage="出题", status="done", tasks=len(stage_task.checks))

    def validate_outline(value: ReverseOutline) -> None:
        validate_reverse_outline(value, stage_task, int(contract.lessons or 0))

    outline_rule = (
        f"必须恰好返回 {contract.lessons} 课，n 从 1 连续递增；"
        "每课一个可观察的新能力，requires 只填更早课号；"
        "assesses 只填 assessment.checks 的 key，每个 key 全课恰好一次，final 项必须由最后一课绑定；"
        "同一阶段的课时必须连续排列且 stage 名称完全一致，阶段不能中断后重新出现；"
        "每个新阶段第一课的 requires 必须至少包含上一阶段的一课；"
        "每课补齐 demo、practice、evidence、recover；"
        "顶层 terms 声明本课程核心术语（key 用小写英文或拼音 slug 如 variable/quote；term、meaning、purpose 必填，"
        "example、misconception 尽量填写；每课 terms 列出本课首次讲解的术语 key，所有声明术语都必须至少出现一次）；"
        "顶层 environments 声明本课程实践环境（key 用小写英文或拼音 slug；name、kind、purpose、setup 步骤、verify 步骤必填，"
        f"kind 只允许 {'、'.join(ENVIRONMENT_KINDS)}；每课 environment 填本课使用的环境 key，所有声明环境都必须至少被一课使用）；"
        "术语只在概念首次出现的课讲解，不要在后面课时提前列未到教学时机的术语；"
        "环境 setup/verify 要具体到学习者能照做的本地操作，不新增未提供的外部服务或网络资源。"
        "容量与先修硬规则：起点只以 contract.level 与 contract.known 为准，超出起点的技能必须在首次使用前安排教学（同课 terms 列出并在该课讲解），不能默认已会；"
        "合同与验收没有要求的可选机制（例如为美化报错额外加 try/except、额外参数校验、重构函数）不要加入；"
        "每课只围绕 1 个主能力，demo 最多 3 个连续步骤、practice 最多 2 项任务；"
        "若完成某课所需时间超过 minutes_per_lesson，必须删减演示/练习或后移内容，不能靠堆叠步骤硬塞。"
        "若输入包含 current_outline 与 review_feedback，必须基于 current_outline 逐条落实 review_feedback 中全部 blocking 意见，"
        "保留未被指出的术语、环境、前置与验收绑定，只做必要修改后输出完整的新 outline。"
        "多条意见冲突时按此优先级处理：load 意见优先——按 suggestion 删减、压缩或后移，修订后本课不得新增演示步骤或新前置；"
        "prerequisites 意见若要求补一项本课放不下的前置，应把依赖该前置的动作后移到后续课（在那里先教后用）；"
        "若该动作不是交付或验收所必需的，直接删去该可选动作；不得把新知识点堆进已经排满的课；"
        "terms 意见把术语补到首次讲解课；assessment 意见由 assessment 修订处理，outline 只调整被指出的验收绑定。"
        "每条 blocking 都要解决，不能为修复一条而引入新的前置缺口、术语缺失或内容超载。"
    )
    await emit_event(stage="讲解", status="start", message="由验收动作反推逐课能力路线")
    feedback = ""
    outline: ReverseOutline | None = None
    review: ReverseReview | None = None
    compiled: dict[str, Any] | None = None

    def structure_feedback(reason: str) -> str:
        return (
            f"- [structure] 结构检查未通过：{reason[:600]}；"
            "suggestion: 严格按规则输出完整的新 outline，保留 current_outline 中未被指出的内容。"
        )

    for review_round in range(1, review_rounds + 1):
        outline_data: dict[str, Any] = {
            "goal": contract.deliverable,
            "contract": contract.model_dump(),
            "assessment": stage_task.model_dump(),
            "domain": domain.model_dump() if hasattr(domain, "model_dump") else domain,
            "lessons": contract.lessons,
            "minutes_per_lesson": contract.minutes_per_lesson,
            "knowledge_hash": research_hash,
            "research": research_context,
        }
        if feedback:
            outline_data["review_round"] = review_round
            outline_data["review_feedback"] = feedback
            if outline is not None:
                outline_data["current_outline"] = outline.model_dump()
            update(f"按独立审校意见修订 {contract.lessons} 课能力路线")
        else:
            update(f"反推 {contract.lessons} 课能力路线与先修依赖")
        try:
            outline = await call_role(
                "reverse_outline",
                outline_data,
                ReverseOutline,
                validate_outline,
                outline_rule,
            )
            # Compile before asking for an independent review.  This binds the
            # outline to the real engine plan and turns engine-side structural
            # rejections into concrete feedback instead of a late hard failure.
            compiled = compile_reverse(stage_task, outline, contract, lessons=int(contract.lessons or 0))
        except Exception as exc:
            detail = str(getattr(exc, "detail", exc))
            # call_role already retries schema/validation failures once with
            # the validator's feedback.  Only engine-side structural rejects
            # need an extra revision round here.
            if not isinstance(exc, ReverseError):
                raise
            if review_round >= review_rounds:
                raise ReverseError(
                    "outline_repair",
                    f"大纲经过 {review_rounds} 轮修订仍未通过结构检查：{detail[:400]}",
                ) from None
            feedback = structure_feedback(detail)
            update("大纲未通过结构检查，按具体问题修订路线")
            await emit_event(stage="审校", status="retry", blocking=1, scope="structure")
            continue
        update("独立审校大纲：术语、环境、先修与验收是否对齐")

        def validate_review(value: ReverseReview) -> None:
            validate_reverse_review(value, outline, stage_task, contract)

        review = await call_role(
            "reverse_review",
            {
                "goal": contract.deliverable,
                "contract": contract.model_dump(),
                "assessment": stage_task.model_dump(),
                "outline": outline.model_dump(),
                "domain": domain.model_dump() if hasattr(domain, "model_dump") else domain,
                "lessons": contract.lessons,
                "minutes_per_lesson": contract.minutes_per_lesson,
            },
            ReverseReview,
            validate_review,
            "返回 findings 数组；没有实质缺陷时返回 {\"findings\": []}。"
            "每条 finding 含 severity(blocking|minor)、category(requirements|prerequisites|terms|environment|assessment|stage|load)、"
            "evidence、suggestion、lessons（相关课号数组）。"
            "blocking 仅用于会导致学习者无法达成交付目标、或无法按大纲实施与验收的实质缺陷："
            "例如缺少关键前置能力或最终验收覆盖不到某课、术语首次讲解晚于实际使用、"
            "环境 setup/verify 步骤无法完成本课实操、验收项与课程能力明显脱节、阶段容量与本课 minutes_per_lesson 明显冲突。"
            "判断 prerequisites 时，同一课内 outline.terms 已列出并在该课首次讲解的能力视为正在该课教学，不算缺少前置；"
            "只有直接要求学习者独立使用既未在 contract.known、更早课也未在本课 terms 出现的能力才标 blocking；"
            "可选扩展、可照抄示例的辅助步骤标 minor。"
            "判断 load 时，以 outline 的 demo 与 practice 在 minutes_per_lesson 内能否让 contract.level 水平的学习者完成演示与独立实操为准；"
            "若明显需要同时新增多个未掌握步骤而超出时长，标 blocking；仅表述可精简标 minor。"
            "evidence 必须逐字引用给定 outline、assessment 或 contract 中真实存在的原文（连续片段，不改写不概括），"
            "suggestion 写出具体修改方向；轻微措辞或可读性建议标 minor。"
            "不要为了显得认真而编造问题；只有确实存在实质缺陷才标 blocking。",
        )
        blocking = [item for item in review.findings if item.severity == "blocking"]
        if not blocking:
            break
        if review_round >= review_rounds:
            summary = "；".join(
                f"[{item.category}] {item.evidence[:80]} → {item.suggestion[:80]}" for item in blocking[:4]
            )
            raise ReverseError("outline_review", f"独立大纲审校仍有 {len(blocking)} 个阻断问题：{summary}")
        feedback = "\n".join(
            f"- [{item.category}] evidence: {item.evidence}；suggestion: {item.suggestion}"
            + (f"；lessons: {item.lessons}" if item.lessons else "")
            for item in blocking[:8]
        )
        if any(item.category == "assessment" for item in blocking):
            # A blocking finding that quotes the assessment cannot be resolved by
            # revising the outline: revise the assessment first, then let the next
            # outline attempt bind its checks. Without this branch two identical
            # review rounds can only end in ReverseError.
            update("按独立审校意见修订结课实作与验收证据")
            stage_task = await call_role(
                "reverse_assess",
                {**assessment_data, "review_round": review_round, "review_feedback": feedback},
                ReverseAssessment,
                validate_assessment,
                assessment_rule,
            )
        await emit_event(stage="审校", status="retry", blocking=len(blocking))

    if compiled is None:  # pragma: no cover - the loop only breaks after a compiled outline
        compiled = compile_reverse(stage_task, outline, contract, lessons=int(contract.lessons or 0))
    compiled["review"] = review.model_dump() if review is not None else {"findings": []}
    await emit_event(stage="讲解", status="done", lessons=len(outline.lessons), milestones=len({item.stage for item in outline.lessons}))
    return compiled, stage_task, outline


async def plan_with_engine(run, provider, contract, domain, *, research_hash: str = "",
                           research_context: dict[str, Any] | None = None, update=None, emit=None):
    """Full reverse-planning step returning validated Lore ``CourseFacts``."""
    compiled, _assessment, _outline = await reverse_plan(
        run, provider, contract, domain, research_hash,
        research_context=research_context, update=update, emit=emit
    )
    facts = build_facts(compiled, contract, domain=domain, research_hash=research_hash)
    return facts, compiled
