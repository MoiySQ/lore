from lore_curriculum.evaluation import CaseResult, aggregate
from lore_curriculum.schemas import Finding, ValidationReport


def report(*, passed: bool, score: float, coverage: float = 1) -> ValidationReport:
    return ValidationReport(
        passed=passed, score=score, coverage=coverage,
        findings=[] if passed else [Finding(code="capacity", detail="无法在限制内完成")],
    )


def test_aggregate_separates_feasible_quality_from_infeasible_detection():
    rows = [
        CaseResult("ok", 1, report(passed=True, score=.9),
                   report(passed=True, score=.9), True),
        CaseResult("bad", 1, report(passed=False, score=.2, coverage=0),
                   report(passed=False, score=.2, coverage=0), False),
    ]
    summary = aggregate(rows)
    assert summary["accuracy"] == 1
    assert summary["feasible_cases"] == 1
    assert summary["minimum_score"] == 90
    assert summary["average_score"] == 90
    assert summary["infeasible_accuracy"] == 1
