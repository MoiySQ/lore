"""课程术语表的轻量解析与课件匹配。

术语表是课程产物的一部分，解析必须是确定性的，避免为了给课件加释义
再发起模型请求。支持仓库模板中的 ``**术语**:``、定义和 ``_Avoid_:`` 格式。
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import re
from typing import Any


@dataclass(frozen=True)
class GlossaryEntry:
    term: str
    aliases: tuple[str, ...]
    short_definition: str
    status: str
    course_context: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "term": self.term,
            "aliases": list(self.aliases),
            "short_definition": self.short_definition,
            "status": self.status,
            "course_context": self.course_context,
        }


_TERM = re.compile(r"^\*\*(?P<term>[^*]+?)\*\*\s*:\s*$")
_AVOID = re.compile(r"^_Avoid_:\s*(?P<aliases>.+?)\s*$", re.I)
_HEADING = re.compile(r"^#{1,6}\s+(?P<title>.+?)\s*$")


def parse(source: str) -> list[GlossaryEntry]:
    """Parse a glossary markdown document into stable entries."""
    lines = source.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    context = ""
    status = "待掌握"
    pending: dict[str, Any] | None = None
    entries: list[GlossaryEntry] = []

    def finish() -> None:
        nonlocal pending
        if not pending:
            return
        definition = " ".join(str(pending.get("definition") or "").split()).strip()
        term = str(pending["term"]).strip()
        if term and definition:
            aliases = tuple(
                item.strip(" ，,、;；")
                for item in str(pending.get("aliases") or "").split("、")
                if item.strip(" ，,、;；")
            )
            entries.append(GlossaryEntry(term, aliases, definition, str(pending["status"]), context))
        pending = None

    for raw in lines:
        line = raw.strip()
        heading = _HEADING.match(line)
        if heading:
            title = heading.group("title").strip()
            if title in {"待掌握", "已掌握"}:
                finish()
                status = title
            elif not context and not title.lower().endswith("glossary"):
                context = title
            continue
        term = _TERM.match(line)
        if term:
            finish()
            pending = {"term": term.group("term"), "status": status, "definition": "", "aliases": ""}
            continue
        if pending is None or not line or line.startswith(">"):
            continue
        avoid = _AVOID.match(line)
        if avoid:
            pending["aliases"] = avoid.group("aliases")
            continue
        # A definition may span several prose lines. Ignore markdown emphasis used
        # inside the definition, while retaining the readable text.
        pending["definition"] = f'{pending["definition"]} {line}'.strip()
    finish()
    return entries


def load(base: Path) -> list[GlossaryEntry]:
    try:
        return parse((base / "GLOSSARY.md").read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return []


def for_lesson(entries: list[GlossaryEntry], concepts: list[str] | None = None) -> list[dict[str, Any]]:
    """Return the small, serializable term set used by the reader.

    Concepts are only used as a cheap prioritization hint. We still return the
    complete glossary so aliases appearing in explanatory prose can be marked.
    """
    concept_text = " ".join(concepts or []).casefold()
    ordered = sorted(entries, key=lambda item: (item.term.casefold() not in concept_text, item.term))
    return [item.as_dict() for item in ordered]
