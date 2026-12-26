#!/usr/bin/env python3
"""Offline audit for Lore course self-study material (lessons + quizzes).

Checks only deterministic, explainable signals. It does not call a model and
does not claim that a passing result means the course teaches well.

Usage:
    python audit_course.py <course-dir> [--json] [--check]

Exit codes:
    0  no issues (or --check not given)
    1  --check given and at least one issue was found
    2  course directory could not be read
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from dataclasses import asdict, dataclass, field
from pathlib import Path

DEFAULT_OPENING_PATTERN = r"^(?:假设你|假设我们|假设大家|想象你|设想你|试想)"
DEFAULT_MIN_SECTION_CHARS = 200
DEFAULT_MAX_OPENING_RATIO = 0.5
DEFAULT_MAX_ANSWER_SHARE = 0.5
DEFAULT_MIN_MCQ_FOR_BIAS = 10


@dataclass
class Issue:
    code: str
    message: str
    path: str = ""
    detail: dict = field(default_factory=dict)


def _sections(markdown: str) -> list[str]:
    """Return '## ' sections without their heading line."""
    parts = re.split(r"^##\s+.*$", markdown, flags=re.MULTILINE)
    return [part.strip() for part in parts[1:]]


def _first_paragraph(body: str) -> str:
    for line in body.splitlines():
        line = line.strip()
        if line and not line.startswith("```"):
            return line
    return ""


def _code_block_count(body: str) -> int:
    return len(re.findall(r"^```", body, flags=re.MULTILINE)) // 2


def audit(course_dir: Path) -> dict:
    lessons_dir = course_dir / "lessons"
    if not lessons_dir.is_dir():
        raise FileNotFoundError(f"lessons directory not found: {lessons_dir}")

    md_files = sorted(lessons_dir.glob("*.md"))
    quiz_files = sorted(lessons_dir.glob("*.quiz.json"))
    issues: list[Issue] = []
    if not md_files:
        issues.append(Issue("no_lessons", "no Markdown lessons found", "lessons"))
    opening = re.compile(DEFAULT_OPENING_PATTERN)

    explain_total = example_total = 0
    explain_template = example_template = 0
    shared_template_code = 0
    section_chars: list[int] = []

    for md in md_files:
        rel = md.relative_to(course_dir).as_posix()
        text = md.read_text(encoding="utf-8")
        sections = _sections(text)
        if len(sections) < 2:
            issues.append(Issue("lesson_structure", "lesson needs an explain section and an example section", rel))
            continue
        explain, example = sections[0], sections[1]
        explain_total += 1
        example_total += 1
        for name, body in (("explain", explain), ("example", example)):
            section_chars.append(len(body))
            if len(body) < DEFAULT_MIN_SECTION_CHARS:
                issues.append(Issue(
                    "thin_section", f"{name} section is shorter than {DEFAULT_MIN_SECTION_CHARS} characters",
                    rel, {"section": name, "chars": len(body)},
                ))
            paragraph = _first_paragraph(body)
            if opening.match(paragraph):
                if name == "explain":
                    explain_template += 1
                else:
                    example_template += 1
        if opening.match(_first_paragraph(explain)) and opening.match(_first_paragraph(example)):
            if _code_block_count(explain) and _code_block_count(example):
                shared_template_code += 1
                issues.append(Issue(
                    "shared_template_code_example",
                    "explain and example both open with the same template situation and both include code; "
                    "check that the example adds a genuinely new scenario instead of repeating the explanation",
                    rel,
                ))

    for name, count, total in (
        ("explain", explain_template, explain_total),
        ("example", example_template, example_total),
    ):
        if total and count / total > DEFAULT_MAX_OPENING_RATIO:
            issues.append(Issue(
                "template_opening_ratio",
                f"{name} starts with a template situation in {count}/{total} lessons "
                f"(> {DEFAULT_MAX_OPENING_RATIO:.0%})",
                "", {"section": name, "count": count, "total": total},
            ))

    mcq = 0
    mcq_answers: Counter[int] = Counter()
    by_width: dict[int, Counter[int]] = {}
    open_with_expected = 0
    open_mismatch = 0
    independent_acceptance = 0

    for quiz in quiz_files:
        rel = quiz.relative_to(course_dir).as_posix()
        try:
            payload = json.loads(quiz.read_text(encoding="utf-8"))
        except json.JSONDecodeError as exc:
            issues.append(Issue("quiz_json", f"invalid JSON: {exc}", rel))
            continue
        if not isinstance(payload, dict):
            issues.append(Issue("quiz_json", "quiz root must be an object", rel))
            continue
        for bucket, items in payload.items():
            if not isinstance(items, list):
                continue
            for idx, item in enumerate(items):
                if not isinstance(item, dict):
                    continue
                label = f"{bucket}[{idx}]"
                q = str(item.get("q", "")).strip()
                if not q:
                    issues.append(Issue("quiz_missing_question", f"{label} has an empty question", rel))
                if bucket == "独立验收":
                    independent_acceptance += 1
                opts = item.get("opts")
                if isinstance(opts, list) and opts:
                    mcq += 1
                    ans = item.get("ans")
                    if not isinstance(ans, int) or isinstance(ans, bool) or not (0 <= ans < len(opts)):
                        issues.append(Issue(
                            "mcq_answer_out_of_range", f"{label} ans={ans!r} does not index its {len(opts)} options",
                            rel, {"label": label},
                        ))
                    else:
                        mcq_answers[ans] += 1
                        by_width.setdefault(len(opts), Counter())[ans] += 1
                    cleaned = [str(o).strip() for o in opts]
                    if len(set(cleaned)) != len(cleaned):
                        issues.append(Issue("mcq_duplicate_options", f"{label} has duplicate options", rel, {"label": label}))
                    if any(not o for o in cleaned):
                        issues.append(Issue("mcq_empty_option", f"{label} has an empty option", rel, {"label": label}))
                    continue
                # Open question. Only compare when both fields actually exist and
                # expected_output is non-empty: "独立验收" records carry criteria
                # and answer but intentionally no expected_output.
                if item.get("kind") == "开放题" and item.get("expected_output"):
                    open_with_expected += 1
                    expected = item.get("expected_output")
                    answer = item.get("answer")
                    if isinstance(expected, str) and isinstance(answer, str):
                        if expected.strip() and answer.strip() and expected.strip() != answer.strip():
                            open_mismatch += 1
                            issues.append(Issue(
                                "open_answer_mismatch",
                                f"{label} answer differs from expected_output",
                                rel, {"label": label},
                            ))

    for width, answers in sorted(by_width.items()):
        total = sum(answers.values())
        if total < DEFAULT_MIN_MCQ_FOR_BIAS:
            continue
        top_idx, top_count = answers.most_common(1)[0]
        # A 50% threshold would reject every odd-sized binary sample.
        limit = 0.75 if width == 2 else DEFAULT_MAX_ANSWER_SHARE
        if top_count / total > limit:
            issues.append(Issue(
                "mcq_answer_position_bias",
                f"correct option is at index {top_idx} in {top_count}/{total} questions with {width} options "
                f"(> {limit:.0%}); a student can score by position guessing",
                "", {"top_index": top_idx, "count": top_count, "total": total, "width": width},
            ))
        missing = [i for i in range(width) if i not in answers]
        if total >= 20 and missing:
            issues.append(Issue(
                "mcq_answer_position_unused",
                f"option positions {missing} are never correct across {total} questions with {width} options",
                "", {"unused": missing, "total": total, "width": width},
            ))

    return {
        "audit_version": 1,
        "course_dir": str(course_dir),
        "summary": {
            "lessons": len(md_files),
            "quiz_files": len(quiz_files),
            "explain_template_openings": explain_template,
            "example_template_openings": example_template,
            "shared_template_code_examples": shared_template_code,
            "single_choice_questions": mcq,
            "correct_option_distribution": {str(k): v for k, v in sorted(mcq_answers.items())},
            "open_questions_with_expected_output": open_with_expected,
            "open_answer_mismatches": open_mismatch,
            "independent_acceptance_items": independent_acceptance,
            "min_section_chars": min(section_chars) if section_chars else 0,
        },
        "issues": [asdict(issue) for issue in issues],
        "passed": not issues,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Audit Lore course lessons and quizzes offline.")
    parser.add_argument("course_dir", type=Path)
    parser.add_argument("--json", action="store_true", help="emit machine-readable JSON")
    parser.add_argument("--check", action="store_true", help="exit 1 when issues are found")
    args = parser.parse_args(argv)
    try:
        report = audit(args.course_dir)
    except (OSError, UnicodeDecodeError) as exc:
        print(f"audit_course: {exc}", file=sys.stderr)
        return 2

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        s = report["summary"]
        print(f"course: {report['course_dir']}")
        print(
            f"lessons={s['lessons']} quiz_files={s['quiz_files']} "
            f"explain_template={s['explain_template_openings']} "
            f"example_template={s['example_template_openings']} "
            f"shared_template_code={s['shared_template_code_examples']} "
            f"mcq={s['single_choice_questions']} "
            f"correct_positions={s['correct_option_distribution']} "
            f"open_mismatches={s['open_answer_mismatches']}"
        )
        for issue in report["issues"]:
            where = f" [{issue['path']}]" if issue["path"] else ""
            print(f"  - {issue['code']}{where}: {issue['message']}")
        print("RESULT:", "PASS" if report["passed"] else f"ISSUES ({len(report['issues'])})")

    if args.check and not report["passed"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
