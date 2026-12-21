from __future__ import annotations

import json
from pathlib import Path

from .engine import design
from .schemas import CurriculumPlan, Request


def load_request(path: str | Path) -> Request:
    value = json.loads(Path(path).read_text(encoding="utf-8"))
    return Request.model_validate(value.get("request", value))


def save_plan(plan: CurriculumPlan, path: str | Path) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(plan.to_json() + "\n", encoding="utf-8")


def design_file(source: str | Path, output: str | Path) -> CurriculumPlan:
    plan = design(load_request(source))
    save_plan(plan, output)
    return plan
