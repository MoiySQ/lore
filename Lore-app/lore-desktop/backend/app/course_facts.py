"""Validated, versioned facts. Model proposals have no paths or write access."""
from __future__ import annotations

from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Annotated, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, model_validator

from .course_domains import select_domain

FILE = "course-facts.json"
VERSION = "course-compiler.3"
Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1200)]


def normalize_key(value: str) -> str:
    """Convert model-generated references into stable engine-safe identifiers.

    The model often uses human-readable Chinese labels for internal IDs even though
    the engine requires ASCII keys. Keeping this conversion deterministic means all
    references to the same label are rewritten consistently before graph validation.
    Valid keys are returned unchanged.
    """
    raw = str(value or "").strip()
    if re.fullmatch(r"[a-z][a-z0-9.-]{0,63}", raw):
        return raw
    parts: list[str] = []
    for char in raw.casefold():
        if "a" <= char <= "z" or "0" <= char <= "9" or char in ".-":
            parts.append(char)
        else:
            parts.append(f"-u{ord(char):x}-")
    key = re.sub(r"-+", "-", "".join(parts)).strip(".-")
    if not key or not key[0].isalpha():
        key = f"x-{key}" if key else "x-empty"
    if len(key) > 64:
        key = f"{key[:55].rstrip('.-')}-{hashlib.sha1(raw.encode()).hexdigest()[:8]}"
    return key


Key = Annotated[
    str,
    BeforeValidator(normalize_key),
    StringConstraints(pattern=r"^[a-z][a-z0-9.-]{0,63}$"),
]

LessonKey = Annotated[
    str,
    StringConstraints(pattern=r"^[a-z0-9]+([.-][a-z0-9]+)*$", max_length=100),
]


def canonical(value) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"),
                      default=lambda obj: obj.model_dump(mode="json"))


def digest(value) -> str:
    return hashlib.sha256(value if isinstance(value, bytes) else canonical(value).encode()).hexdigest()


class Fact(BaseModel):
    model_config = ConfigDict(extra="forbid")


CapabilityType = Literal["concept", "procedure", "representation", "decision", "construction", "verification", "transfer"]
VerificationMode = Literal["exact_result", "tolerance_result", "choice", "artifact_evidence", "rubric", "hybrid"]


class DomainProfile(Fact):
    domain_id: str = "general"
    artifact_mode: str = "作品"
    verification_mode: VerificationMode = "hybrid"
    risk_level: Literal["low", "medium", "high"] = "low"
    source_policy: list[str] = Field(default_factory=lambda: ["教材", "权威参考资料"])
    toolchain: list[str] = Field(default_factory=list)
    common_misconceptions: list[str] = Field(default_factory=list)


def domain_profile(goal: str) -> DomainProfile:
    """Select an initial domain policy from the requested learning outcome."""
    return DomainProfile(**select_domain(goal))


class LearningContract(Fact):
    subject: Text
    level: Text
    known: list[Text] = Field(default_factory=list)
    environment: Text
    deliverable: Text
    must_have: list[Text] = Field(min_length=1, max_length=40)
    acceptance: list[Text] = Field(min_length=1)
    constraints: list[Text] = Field(default_factory=list)
    assumptions: list[Text] = Field(default_factory=list)
    out_of_scope: list[Text] = Field(default_factory=list)
    minutes_per_lesson: int = Field(default=40, ge=1, le=1440)
    lessons: int | None = Field(default=None, ge=1, le=120)
    route: str = "自动"

    def validate_goal(self, goal: str) -> None:
        for item in [self.subject, self.deliverable, self.environment, *self.known,
                     *self.constraints, *self.must_have, *self.acceptance, *self.assumptions]:
            if re.search(r"只处理本轮|本轮(?:指定的)?角色|本轮\s*\w+\s*角色|不产出后续能力卡", item, re.I):
                raise ValueError("学习契约混入了内部生成指令，请仅保留学习者的要求")
            if re.search(r"(?:只|仅|限定)(?:能|可)?(?:使用|用)?\s*(?:Python\s*)?标准库", goal, re.I):
                if re.search(r"之外的第三方(?:库|包)|(?<!不)(?:允许|可以)使用第三方(?:库|包)", item):
                    if not re.search(r"标准库(?:以|之)外", item):
                        raise ValueError("仅使用标准库与允许第三方包的条件冲突")

    @model_validator(mode="after")
    def distinct(self) -> Self:
        if set(self.must_have) & (set(self.assumptions) | set(self.out_of_scope)):
            raise ValueError("明确要求与假设或排除项冲突")
        if len(set(self.must_have)) != len(self.must_have):
            raise ValueError("明确要求重复")
        return self


class Candidate(Fact):
    name: Text
    prerequisites: list[Text]
    evidence: Text
    transfer: Text
    kind: CapabilityType = "concept"


class Proposal(Fact):
    capabilities: list[Candidate] = Field(min_length=1, max_length=40)


class Interface(Fact):
    id: Key
    name: Text
    input: Text
    output: Text
    error_policy: Text


class Format(Fact):
    id: Key
    name: Text
    fields: list[Text] = Field(min_length=1)


class ProjectContract(Fact):
    files: list[Text]
    interfaces: list[Interface]
    formats: list[Format]


class Capability(Fact):
    id: Key
    name: Text
    requires: list[Key]
    evidence: Text
    transfer: Text
    covers: list[int]
    kind: CapabilityType = "concept"
    verification: VerificationMode
    interfaces: list[Key] = Field(default_factory=list)
    formats: list[Key] = Field(default_factory=list)

    @model_validator(mode="after")
    def distinct_links(self) -> Self:
        if len(set(self.requires)) != len(self.requires):
            raise ValueError(f"{self.id} 前置能力重复")
        if len(set(self.covers)) != len(self.covers):
            raise ValueError(f"{self.id} 覆盖需求重复")
        if len(set(self.interfaces)) != len(self.interfaces):
            raise ValueError(f"{self.id} 接口重复")
        if len(set(self.formats)) != len(self.formats):
            raise ValueError(f"{self.id} 格式重复")
        return self


class Lesson(Fact):
    title: Text
    teaches: list[Key] = Field(min_length=1)
    goal: Text

    @model_validator(mode="after")
    def distinct_teaches(self) -> Self:
        if len(set(self.teaches)) != len(self.teaches):
            raise ValueError(f"{self.title} 重复教授能力")
        return self


class Milestone(Fact):
    id: Key
    deliverable: Text
    evidence: list[Text] = Field(min_length=2)
    variant: Text
    lessons: list[Lesson] = Field(min_length=1)


class MilestonePlan(Fact):
    project: ProjectContract
    capabilities: list[Capability] = Field(min_length=1, max_length=160)
    milestones: list[Milestone] = Field(min_length=1, max_length=40)
    final_checks: list[int]


def indexed(items):
    result = {item.id: item for item in items}
    if len(result) != len(items):
        raise ValueError("对象 ID 重复")
    return result


class CourseFacts(Fact):
    version: Literal["course-compiler.3"] = VERSION
    contract: LearningContract
    plan: MilestonePlan
    domain: DomainProfile = Field(default_factory=DomainProfile)
    research_hash: str = ""

    @model_validator(mode="after")
    def validate_graph(self) -> Self:
        plan = self.plan
        cards = indexed(plan.capabilities)
        indexed(plan.milestones)
        interfaces = indexed(plan.project.interfaces)
        formats = indexed(plan.project.formats)
        covered, taught, titles = set(), set(), set()
        for stage in plan.milestones:
            if len(set(stage.evidence)) < 2:
                raise ValueError(f"{stage.id} 验收证据重复")
            for lesson in stage.lessons:
                if lesson.title in titles:
                    raise ValueError(f"{stage.id} 课名重复")
                titles.add(lesson.title)
                for key in lesson.teaches:
                    if key in taught or key not in cards:
                        raise ValueError(f"{key} 未定义或重复教授")
                    card = cards[key]
                    if missing := set(card.requires) - taught:
                        raise ValueError(f"{key} 前置未教或存在环 {sorted(missing)}")
                    if set(card.interfaces) - interfaces.keys() or set(card.formats) - formats.keys():
                        raise ValueError(f"{key} 引用未知接口或格式")
                    covered.update(card.covers)
                taught.update(lesson.teaches)
        if taught != cards.keys():
            raise ValueError(f"未安排能力 {sorted(cards.keys() - taught)}")
        required = set(range(1, len(self.contract.must_have) + 1))
        if required != covered or required != set(plan.final_checks):
            raise ValueError(f"能力和结课验收均须覆盖需求编号 {sorted(required)}，现为 {sorted(covered)}、{plan.final_checks}")
        if self.contract.lessons != len(titles):
            raise ValueError(f"约定 {self.contract.lessons} 课，实际 {len(titles)} 课")
        return self

    def outlines(self) -> list[dict]:
        cards = indexed(self.plan.capabilities)
        owners, result = {}, []
        for stage in self.plan.milestones:
            for n, lesson in enumerate(stage.lessons, 1):
                seq = len(result) + 1
                # A one-capability lesson keeps the capability key as its stable
                # runtime identity. This lets progress and generated artifacts
                # survive plan projections without introducing a second ID map.
                key = lesson.teaches[0] if len(lesson.teaches) == 1 else f"lesson.{seq:03}"
                requires = list(dict.fromkeys(r for c in lesson.teaches for r in cards[c].requires))
                prereqs = list(dict.fromkeys(owners[r] for r in requires))
                checkpoint = None
                if n == len(stage.lessons):
                    checks = list(stage.evidence)
                    if seq == self.contract.lessons:
                        checks.extend(self.contract.acceptance)
                        checks.extend(self.contract.must_have[i - 1] for i in self.plan.final_checks)
                    checkpoint = {"task": stage.deliverable, "variant": stage.variant,
                                  "evidence": "\n".join(dict.fromkeys(checks))}
                    prereqs = [node["id"] for node in result]
                result.append(dict(id=key, sequence=seq, milestone_id=stage.id, title=lesson.title,
                                   goal=lesson.goal, teaches=lesson.teaches, requires=requires,
                                   prerequisites=prereqs, checkpoint=checkpoint))
                owners.update(dict.fromkeys(lesson.teaches, key))
        return result

    def curriculum(self, *, enriched=False, outlines: list[dict] | None = None) -> dict:
        cards = indexed(self.plan.capabilities)
        nodes, edges = [], []
        for row in outlines if outlines is not None else self.outlines():
            caps = [cards[c] for c in row["teaches"]]
            task = row["checkpoint"]
            # ``construction`` describes a hands-on capability. The engine's
            # ``实验`` kind is reserved for a milestone checkpoint that
            # validates previously learned nodes and therefore must carry
            # non-empty prerequisites. Earlier lessons can be hands-on
            # ``实操`` lessons without being checkpoint experiments.
            # Engine ``实验`` nodes must point at previously completed nodes.
            # A one-lesson milestone can still carry an acceptance task, but
            # without prerequisites it is an executable ``实操`` lesson.
            if task and row["prerequisites"]:
                kind = "实验"
            elif any(c.kind == "construction" for c in caps):
                kind = "实操"
            else:
                kind = "概念"
            node = dict(id=row["id"], title=row["title"], objective=row["goal"], kind=kind,
                        problem="；".join(c.transfer for c in caps), prerequisites=row["prerequisites"],
                        concepts=[c.name for c in caps], resources=[], pitfalls=[], realworld="",
                        practice=task["task"] if task else "；".join(c.evidence for c in caps), status="未开始")
            if enriched:
                node.update(checkpoint=task, teaches=row["teaches"], requires=row["requires"])
            nodes.append(node)
            edges.extend({"from": p, "to": row["id"], "reason": "前置能力"} for p in row["prerequisites"])
        return {"nodes": nodes, "edges": edges}

    def scope(self, index: int, *, outlines: list[dict] | None = None) -> dict:
        rows = outlines if outlines is not None else self.outlines()
        if not 1 <= index <= len(rows):
            raise IndexError("课程序号越界")
        row = rows[index - 1]
        cards = indexed(self.plan.capabilities)
        relevant = set(row["teaches"] + row["requires"])
        if row["checkpoint"]:
            relevant.update(c for item in rows[:index] for c in item["teaches"])
        selected = [c for c in self.plan.capabilities if c.id in relevant]
        project = self.plan.project
        scope = dict(lesson=row, domain=self.domain, research_hash=self.research_hash,
                    level=self.contract.level, known=self.contract.known,
                    environment=self.contract.environment, constraints=self.contract.constraints,
                    assumptions=self.contract.assumptions, out_of_scope=self.contract.out_of_scope,
                    minutes=self.contract.minutes_per_lesson, capabilities=selected,
                    previous=[dict(id=r["id"], goal=r["goal"], taught=[cards[c].name for c in r["teaches"]])
                              for r in rows[max(0, index-3):index-1]],
                    project=dict(files=project.files,
                                 interfaces=[i for i in project.interfaces if any(i.id in c.interfaces for c in selected)],
                                 formats=[f for f in project.formats if any(f.id in c.formats for c in selected)]))
        from .course_templates import select
        scope["template"] = select(scope).context()
        return scope


@lru_cache(maxsize=32)
def _parse(raw: bytes) -> CourseFacts:
    return CourseFacts.model_validate_json(raw)


def load(base: Path) -> CourseFacts | None:
    try:
        return _parse((base / FILE).read_bytes())
    except FileNotFoundError:
        return None


def save(base: Path, facts: CourseFacts) -> None:
    """Atomically persist a validated course fact snapshot."""
    base.mkdir(parents=True, exist_ok=True)
    target = base / FILE
    fd, temporary = tempfile.mkstemp(prefix=f".{FILE}.", dir=base)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(canonical(facts).encode("utf-8"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, target)
    finally:
        try:
            os.unlink(temporary)
        except FileNotFoundError:
            pass


