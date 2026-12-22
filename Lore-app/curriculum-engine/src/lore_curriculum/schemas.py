from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator, model_validator

Text = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Level = Literal["unknown", "reported", "explained", "assisted", "independent", "transfer"]


class Record(BaseModel):
    model_config = ConfigDict(extra="forbid", validate_assignment=True)


class LearnerProfile(Record):
    skills: dict[Text, Level] = Field(default_factory=dict)
    background: str = ""
    resources: list[Text] = Field(default_factory=list)
    unavailable: list[Text] = Field(default_factory=list)
    retention_days: int = Field(default=14, ge=1)

    def mastered(self) -> set[str]:
        return {k for k, v in self.skills.items() if v in {"independent", "transfer"}}


class LearningOutcome(Record):
    goal: Text
    learner: LearnerProfile = Field(default_factory=LearnerProfile)
    lessons: int | None = Field(default=None, ge=1, le=120)
    minutes: int | None = Field(default=None, gt=0)
    session_minutes: int = Field(default=45, gt=0)
    research: list[Text] = Field(default_factory=list)


class AssessmentRequirement(Record):
    """One observable obligation extracted from the final assessment.

    ``id`` is stable across wording changes.  The remaining fields let the
    reverse auditor check the action itself, its evidence, and the resources
    and terms that must exist before the action can be performed.
    """

    id: Text
    action: Text
    evidence: Text
    prerequisites: list[Text] = Field(default_factory=list)
    resources: list[Text] = Field(default_factory=list)
    terms: list[Text] = Field(default_factory=list)


class AssessmentStep(Record):
    """One ordered action in the final assessment task.

    This is intentionally more concrete than a capability.  It is the
    smallest unit the reverse auditor can independently replay.
    """

    id: Text
    action: Text
    evidence: Text
    capability: Text
    prerequisites: list[Text] = Field(default_factory=list)
    resources: list[Text] = Field(default_factory=list)
    terms: list[Text] = Field(default_factory=list)
    covers: list[Text] = Field(default_factory=list)


class AssessmentSpec(Record):
    task: Text
    evidence: Text
    failure: Text
    targets: list[Text] = Field(min_length=1)
    @model_validator(mode="before")
    @classmethod
    def _one_target_set(cls, data):
        if not isinstance(data, dict) or "final_capabilities" not in data:
            return data
        data = data.copy()
        final = data.pop("final_capabilities")
        if "targets" in data and final != data["targets"]:
            raise ValueError("final_capabilities 与 targets 冲突")
        data["targets"] = final
        return data

    @property
    def final_capabilities(self):
        return self.targets

    # Stable evidence identifiers are the contract between reverse planning
    # and the candidate capability graph. They are optional for old requests.
    requirements: list[AssessmentRequirement] = Field(default_factory=list)
    steps: list[AssessmentStep] = Field(default_factory=list)

    @field_validator("requirements", mode="before")
    @classmethod
    def _normalize_requirements(cls, value):
        if not value:
            return []
        result = []
        for index, item in enumerate(value, 1):
            if isinstance(item, str):
                result.append({
                    "id": f"requirement.{index}",
                    "action": item,
                    "evidence": item,
                })
            else:
                result.append(item)
        return result


class Concept(Record):
    id: Text
    title: Text
    requires: list[Text] = Field(default_factory=list)


class Term(Concept):
    at: Text
    meaning: Text
    purpose: Text
    example: Text
    misconception: Text
    aliases: list[Text] = Field(default_factory=list)
    original: str = ""
    later: list[Text] = Field(default_factory=list)


class Artifact(Record):
    id: Text
    source: Text


class EnvironmentRequirement(Record):
    id: Text
    name: str = ""
    kind: Text = "generic"
    at: Text
    purpose: Text
    owner: Text
    directory: Text
    setup: Text
    run: Text
    verify: Text
    cleanup: Text
    recover: Text
    resources: list[Text] = Field(default_factory=list)
    status: Literal["unprepared", "prepared", "running", "passed", "failed", "unverified"] = "unverified"


class Capability(Concept):
    introduces: list[Text] | None = None
    alternatives: list[list[Text]] = Field(default_factory=list)
    terminology: list[Text] = Field(default_factory=list)
    uses: list[Text] = Field(default_factory=list)
    creates: list[Text] = Field(default_factory=list)
    environment: Text | None = None
    needs: list[Text] = Field(default_factory=list)
    minutes: int = Field(default=30, gt=0)
    demo: Text
    practice: Text
    evidence: Text
    recover: Text
    milestone: str = ""
    recall: str = ""
    why: str = ""
    # A capability must state which observable assessment requirements it
    # covers. This lets the engine audit the model's candidate graph
    # independently of the wording used in the lesson content.
    covers: list[Text] = Field(default_factory=list)


class Request(LearningOutcome):
    sequence: list[Text] = Field(default_factory=list)
    assessment: AssessmentSpec
    capabilities: list[Capability] = Field(min_length=1)
    terms: list[Term] = Field(default_factory=list)
    environments: list[EnvironmentRequirement] = Field(default_factory=list)


class EngineRequest(BaseModel):
    """Stable JSON envelope accepted by the standalone CLI."""

    model_config = ConfigDict(extra="forbid")
    request: Request
    metadata: dict[str, str] = Field(default_factory=dict)


class Dependency(Record):
    source: Text
    target: Text
    kind: Literal["required", "review", "practice", "recommended", "coverage", "related"]


class LessonPlan(Record):
    id: Text
    teaches: list[Text]
    diagnostic: list[Text] = Field(default_factory=list)
    review: list[Text] = Field(default_factory=list)
    checkpoint: str = ""
    minutes: int
    uses: list[Text] = Field(default_factory=list)
    creates: list[Text] = Field(default_factory=list)
    terms: list[Text] = Field(default_factory=list)
    environment: Text | None = None
    expected: str = ""
    recovery: str = ""


class TeachingState(Record):
    lesson: Text
    explained: list[Text] = Field(default_factory=list)
    assisted: list[Text] = Field(default_factory=list)
    independent: list[Text] = Field(default_factory=list)
    planned_practice: list[Text] = Field(default_factory=list)
    terms: list[Text] = Field(default_factory=list)
    artifacts: list[Artifact] = Field(default_factory=list)
    environments: list[Text] = Field(default_factory=list)
    known: list[Text] = Field(default_factory=list)
    demonstrated: list[Text] = Field(default_factory=list)
    guided: list[Text] = Field(default_factory=list)
    independent_practice: list[Text] = Field(default_factory=list)
    verified: list[Text] = Field(default_factory=list)
    term_defined: list[Text] = Field(default_factory=list)


class Finding(Record):
    code: Text
    node: str = ""
    detail: Text


class ValidationReport(Record):
    findings: list[Finding] = Field(default_factory=list)
    states: list[TeachingState] = Field(default_factory=list)
    scores: dict[str, float] = Field(default_factory=dict)
    score: float = 0
    coverage: float = 0
    passed: bool = False


class CurriculumPlan(Record):
    version: Literal["lce.3"] = "lce.3"
    request: Request
    learner: LearnerProfile
    lessons: list[LessonPlan]
    dependencies: dict[str, list[str]]
    graph: dict[str, list[str]]
    relations: list[Dependency]
    critical_path: list[str]
    minimum_lessons: int
    issues: list[Finding] = Field(default_factory=list)
    states: list[TeachingState] = Field(default_factory=list)
    history: list[list[Finding]] = Field(default_factory=list)
    rounds: int = Field(default=0, ge=0, le=2)
    feasible: bool = False

    def to_json(self) -> str:
        return self.model_dump_json(indent=2)
