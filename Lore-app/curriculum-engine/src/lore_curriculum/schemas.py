from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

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


class AssessmentSpec(Record):
    task: Text
    evidence: Text
    failure: Text
    targets: list[Text] = Field(min_length=1)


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
    at: Text
    purpose: Text
    owner: Text
    directory: Text
    setup: Text
    run: Text
    verify: Text
    cleanup: Text
    recover: Text
    status: Literal["unprepared", "prepared", "running", "passed", "failed", "unverified"] = "unverified"


class Capability(Concept):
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


class Request(LearningOutcome):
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


class TeachingState(Record):
    lesson: Text
    explained: list[Text] = Field(default_factory=list)
    assisted: list[Text] = Field(default_factory=list)
    independent: list[Text] = Field(default_factory=list)
    terms: list[Text] = Field(default_factory=list)
    artifacts: list[Artifact] = Field(default_factory=list)
    environments: list[Text] = Field(default_factory=list)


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
    version: Literal["lce.2"] = "lce.2"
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
