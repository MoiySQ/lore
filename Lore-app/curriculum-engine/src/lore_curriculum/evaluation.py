from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable

from .engine import design, evaluate, repair
from .schemas import Request, ValidationReport


@dataclass(frozen=True)
class CaseResult:
    case_id: str
    repeat: int
    first: ValidationReport
    repaired: ValidationReport
    expected_feasible: bool | None = None
    error: str = ""

    @property
    def passed(self) -> bool:
        return self.repaired.passed

    @property
    def correct(self) -> bool:
        if self.error:
            return False
        if self.expected_feasible is None:
            return self.repaired.passed
        return self.repaired.passed is self.expected_feasible


def failed_case(case_id, repeat, expected_feasible, error):
    report = ValidationReport()
    return CaseResult(case_id, repeat, report, report, expected_feasible, error)


def run_case(
    case_id: str,
    request: Request,
    repeat: int = 1,
    *,
    expected_feasible: bool | None = None,
) -> list[CaseResult]:
    results: list[CaseResult] = []
    for index in range(repeat):
        plan = design(request)
        initial = evaluate(plan)
        current = plan
        repaired = initial
        for _ in range(2):
            if repaired.passed:
                break
            current = repair(current, repaired.findings)
            repaired = evaluate(current)
        results.append(CaseResult(case_id, index + 1, initial, repaired, expected_feasible))
    return results


def aggregate(results: Iterable[CaseResult]) -> dict:
    rows = list(results)
    first_pass = sum(row.first.passed for row in rows)
    repaired_pass = sum(row.repaired.passed for row in rows)
    correct = sum(row.correct for row in rows)
    feasible_rows = [row for row in rows if row.expected_feasible is not False]
    infeasible_rows = [row for row in rows if row.expected_feasible is False]
    scores = [row.repaired.score * 100 for row in feasible_rows if row.repaired.coverage == 1]
    feasible_first = sum(row.first.passed for row in feasible_rows)
    feasible_repaired = sum(row.repaired.passed for row in feasible_rows)
    infeasible_correct = sum(row.correct for row in infeasible_rows)
    return {
        "cases": len(rows),
        "first_pass": first_pass,
        "repaired_pass": repaired_pass,
        "correct": correct,
        "accuracy": correct / len(rows) if rows else 0,
        "feasible_cases": len(feasible_rows),
        "infeasible_cases": len(infeasible_rows),
        "feasible_first_pass": feasible_first,
        "feasible_repaired_pass": feasible_repaired,
        "feasible_pass_rate": feasible_repaired / len(feasible_rows) if feasible_rows else 0,
        "infeasible_correct": infeasible_correct,
        "infeasible_accuracy": infeasible_correct / len(infeasible_rows) if infeasible_rows else 0,
        "hard_defects": sum(bool(row.repaired.findings) for row in rows),
        "minimum_score": min(scores) if scores else 0,
        "average_score": sum(scores) / len(scores) if scores else 0,
        "scored_feasible_cases": len(scores),
        "results": [
            {
                "case_id": row.case_id,
                "repeat": row.repeat,
                "first_passed": row.first.passed,
                "repaired_passed": row.repaired.passed,
                "expected_feasible": row.expected_feasible,
                "correct": row.correct,
                "error": row.error,
                "first_report": row.first.model_dump(mode="json"),
                "repaired_report": row.repaired.model_dump(mode="json"),
                "first_findings": [f.model_dump() for f in row.first.findings],
                "repaired_findings": [f.model_dump() for f in row.repaired.findings],
            }
            for row in rows
        ],
    }
