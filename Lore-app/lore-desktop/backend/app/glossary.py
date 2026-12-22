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


def from_facts(facts: Any) -> list[GlossaryEntry]:
    """Build glossary entries from the structured terms designed by the reverse engine."""
    entries: list[GlossaryEntry] = []
    for item in getattr(facts, "terms", []) or []:
        term = str(getattr(item, "term", "")).strip()
        meaning = str(getattr(item, "meaning", "")).strip()
        if not term or not meaning:
            continue
        aliases = tuple(
            alias
            for alias in (str(value).strip() for value in (getattr(item, "aliases", []) or []))
            if alias
        )
        context_parts: list[str] = []
        purpose = str(getattr(item, "purpose", "")).strip()
        if purpose:
            context_parts.append(purpose)
        example = str(getattr(item, "example", "")).strip()
        if example:
            context_parts.append(f"例：{example}")
        misconception = str(getattr(item, "misconception", "")).strip()
        if misconception:
            context_parts.append(f"常见误区：{misconception}")
        entries.append(
            GlossaryEntry(
                term=term,
                aliases=aliases,
                short_definition=meaning,
                status="待掌握",
                course_context=" ".join(context_parts)[:1200],
            )
        )
    return entries


def for_lesson(
    entries: list[GlossaryEntry],
    concepts: list[str] | None = None,
    key_terms: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Return the small, serializable term set used by the reader.

    Concepts are only used as a cheap prioritization hint. We still return the
    complete glossary so aliases appearing in explanatory prose can be marked.
    """
    concept_text = " ".join(concepts or []).casefold()
    key_names = {str(value).strip().casefold() for value in (key_terms or []) if str(value).strip()}
    ordered = sorted(
        entries,
        key=lambda item: (
            item.term.casefold() not in key_names,
            item.term.casefold() not in concept_text,
            item.term.casefold(),
        ),
    )
    return [item.as_dict() for item in ordered]


def render_from_facts(facts: Any) -> str:
    """Create a deterministic beginner glossary from approved course facts.

    The compiler already owns the names and purposes of capabilities, project
    interfaces, formats, and environments. Turning those facts into a small
    Markdown glossary guarantees that every new course has a usable glossary
    even when the model omitted a separate document.
    """
    rows: list[tuple[str, str, str, str]] = []
    for item in getattr(facts, "terms", []) or []:
        name = str(getattr(item, "term", "")).strip()
        if name:
            rows.append((
                name,
                str(getattr(item, "meaning", "")).strip() or f"本课程的核心术语：{name}。",
                str(getattr(item, "purpose", "")).strip() or "用来理解并完成本课程任务。",
                "、".join(str(alias).strip() for alias in (getattr(item, "aliases", []) or []) if str(alias).strip()),
            ))
    contract = getattr(facts, "contract", None)
    if contract:
        for value in getattr(contract, "known", []) or []:
            text = str(value).strip()
            if text:
                rows.append((text, "学习者在开课时已经说明的背景知识。", "后续课程会把它作为已知起点使用。", ""))
        if getattr(contract, "environment", ""):
            rows.append(("课程环境", str(contract.environment), "说明本课程在哪种环境中完成操作。", ""))
    plan = getattr(facts, "plan", None)
    for item in getattr(plan, "capabilities", []) or []:
        name = str(getattr(item, "name", "")).strip()
        if name:
            rows.append((name, f"本课程要掌握的一项能力：{name}。", str(getattr(item, "evidence", "")).strip() or "通过本课练习观察是否会做。", ""))
    project = getattr(plan, "project", None)
    for item in getattr(project, "interfaces", []) or []:
        name = str(getattr(item, "name", "")).strip()
        if name:
            rows.append((name, f"项目中的一个输入或输出接口，名称是「{name}」。",
                         f"输入：{getattr(item, 'input', '')}；输出：{getattr(item, 'output', '')}", ""))
    for item in getattr(project, "formats", []) or []:
        name = str(getattr(item, "name", "")).strip()
        if name:
            rows.append((name, f"项目中约定数据如何组织的格式，名称是「{name}」。",
                         "帮助不同步骤用一致的方式交换数据。", ""))
    for item in getattr(project, "environments", []) or []:
        name = str(getattr(item, "name", "")).strip()
        if name:
            rows.append((name, f"完成课程实践所需的{getattr(item, 'kind', '课程')}环境。",
                         str(getattr(item, "purpose", "")).strip() or "用于运行和验证课程示例。", ""))

    unique: dict[str, tuple[str, str, str, str]] = {}
    for row in rows:
        unique.setdefault(row[0].casefold(), row)
    lines = ["# 课程名词库", "", "本词库由课程设计事实自动生成。术语第一次出现时应结合本页解释阅读。", ""]
    for term, definition, purpose, aliases in sorted(unique.values(), key=lambda row: row[0].casefold()):
        lines.extend([f"**{term}**:", definition, f"用途：{purpose}"])
        if aliases:
            lines.append(f"_Avoid_: {aliases}")
        lines.append("")
    return "\n".join(lines).rstrip() + "\n"
