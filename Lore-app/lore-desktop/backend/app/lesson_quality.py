"""Local diagnostics for lesson examples and assessment items."""
from __future__ import annotations

import ast
from collections import Counter
import re
from typing import Any

from .learning_contract import CHECKPOINT_ANCHOR, criteria_lines

_FENCE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_META_SECTIONS = {"本课成果", "学习目标", "关键步骤", "最短步骤", "环境与最短步骤", "本课小结"}


class LessonReadabilityError(ValueError):
    pass


def readability_problems(text: str) -> list[str]:
    """Flag concrete repetition and unusually long blocks in new prose drafts."""
    text = text.replace("\r\n", "\n")
    text = re.sub(r"\A---[ \t]*\r?\n[\s\S]*?\r?\n---[ \t]*(?:\r?\n|\Z)", "", text)
    text = re.sub(r"^ {0,3}(`{3,}|~{3,})[^\n]*\n[\s\S]*?^ {0,3}\1[ \t]*$", "", text, flags=re.M)
    text = re.sub(r"^::: (?:svg|flow|code|resources|quiz)\b[^\n]*\n[\s\S]*?^:::[ \t]*$", "", text, flags=re.M)
    headings = re.findall(r"^##[ \t]+(.+)$", text, re.M)
    problems = []
    if len(_META_SECTIONS.intersection(heading.strip() for heading in headings)) >= 3:
        problems.append("删掉重复展开同一过程的目标、步骤和小结，把必要解释放到对应操作旁")
    prose = re.sub(r"^[ \t]*(?:#{1,6}[ \t]|[|]|:::).*$", "", text, flags=re.M)
    paragraphs = [" ".join(block.split()) for block in re.split(r"\n[ \t]*\n", prose) if block.strip()]
    substantive = [block for block in paragraphs if len(block) >= 55]
    if len(substantive) != len(set(substantive)):
        problems.append("正文有重复段落，每段只留一个位置")
    if any(len(block) > 480 and not re.match(r"[-*+] |\d+[.)] ", block) for block in paragraphs):
        problems.append("正文有过长的连续段落，按读者要完成的步骤拆分，并删掉与本课目标无关的细节")
    return problems


def _python_examples(text: str):
    fence = ""
    example: list[str] = []
    language = ""
    start = 0
    for line_number, line in enumerate(text.splitlines(), 1):
        match = _FENCE.fullmatch(line)
        if not fence:
            if match:
                fence, label = match.groups()
                language = label.strip().casefold()
                example, start = [], line_number + 1
        elif match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
            if language in {"python", "py"} and example:
                yield start, "\n".join(example)
            fence = ""
        elif language in {"python", "py"}:
            example.append(line)


def review_lesson(text: str, bank: dict[str, Any]) -> list[dict[str, Any]]:
    findings = []
    for line, code in _python_examples(text):
        try:
            ast.parse(code)
        except SyntaxError as error:
            findings.append({"code": "python_syntax", "line": line + (error.lineno or 1) - 1})
    positions: Counter[int] = Counter()
    questions: set[str] = set()
    for anchor, group in bank.items():
        if not isinstance(group, list):
            continue
        for number, question in enumerate(group, 1):
            if not isinstance(question, dict) or not isinstance(question.get("q"), str):
                continue
            position = {"anchor": anchor, "question": number}
            prompt = " ".join(question["q"].split()).casefold()
            if prompt in questions:
                findings.append({"code": "duplicate_question", **position})
            questions.add(prompt)
            options = question.get("opts")
            if isinstance(options, list) and options:
                answer = question.get("ans")
                normalized = {" ".join(str(option).split()).casefold() for option in options}
                if len(normalized) != len(options) or "" in normalized or len(options) < 2:
                    findings.append({"code": "choice_options", **position})
                if type(answer) is int and 0 <= answer < len(options):
                    positions[answer] += 1
                else:
                    findings.append({"code": "choice_answer", **position})
                if not str(question.get("why") or "").strip():
                    findings.append({"code": "choice_explanation", **position})
            if anchor == CHECKPOINT_ANCHOR:
                criteria = str(question.get("criteria") or "")
                if len(criteria_lines(criteria)) < 2:
                    findings.append({"code": "checkpoint_evidence", **position})
    if positions and sum(positions.values()) >= 3 and len(positions) == 1:
        findings.append({"code": "same_choice_position", "count": sum(positions.values())})
    return findings
