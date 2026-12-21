"""Validated, versioned facts. Model proposals have no paths or write access."""
from __future__ import annotations

from contextlib import suppress
from functools import lru_cache
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, ValidationInfo, model_validator

from .course_domains import select_domain
from .plugin_contracts import EmbeddedPlugin, PluginUse, manifest_for, validate_embedded_plugin, validate_plugin_use

FILE = "course-facts.json"
VERSION = "course-compiler.4"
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


def coerce_plan_payload(value: Any) -> Any:
    """Repair common provider shape drift before strict validation.

    Providers occasionally emit a single prerequisite as a string or describe
    an environment with a short label. These conversions preserve the model's
    meaning and keep the schema gate strict for all other fields.
    """
    if not isinstance(value, dict):
        return value

    def sequence(value: Any) -> Any:
        """Decode a list accidentally returned as a JSON or delimited string."""
        if not isinstance(value, str):
            return value
        raw = value.strip()
        if not raw:
            return []
        try:
            decoded = json.loads(raw)
        except json.JSONDecodeError:
            decoded = None
        if isinstance(decoded, (list, dict)):
            return decoded
        references = re.findall(r"\bcap\.\d+\b", raw)
        if len(references) > 1:
            return list(dict.fromkeys(references))
        return [part.strip() for part in re.split(r"[\s,，;；、\r\n]+", raw) if part.strip()]

    def expand(items: Any) -> Any:
        if not isinstance(items, list):
            return items
        expanded: list[Any] = []
        for item in items:
            if isinstance(item, str):
                references = re.findall(r"\bcap\.\d+\b", item)
                expanded.extend(references if len(references) > 1 else [item])
            else:
                expanded.append(item)
        return list(dict.fromkeys(expanded))

    result = dict(value)
    project = result.get("project")
    if isinstance(project, dict):
        project = dict(project)
        environments = project.get("environments")
        if isinstance(environments, str):
            environments = [environments]
        if isinstance(environments, dict):
            environments = [environments]
        if isinstance(environments, list):
            normalized = []
            for item in environments:
                if isinstance(item, str):
                    label = item.strip()
                    if not label:
                        continue
                    lowered = label.casefold()
                    kind = "web_lab" if any(token in lowered for token in ("web", "靶场", "浏览器")) else "generic"
                    normalized.append(_normalize_environment({
                        "id": normalize_key(label),
                        "name": label,
                        "kind": kind,
                        "purpose": label,
                        "runtime": "本机课程环境",
                        "network": "local",
                    }))
                elif isinstance(item, dict):
                    normalized.append(_normalize_environment(item))
            project["environments"] = normalized
        project["plugins"] = _normalize_project_plugins(project.get("plugins"))
        result["project"] = project
    capabilities = result.get("capabilities")
    if isinstance(capabilities, list):
        normalized_capabilities = []
        for item in capabilities:
            if not isinstance(item, dict):
                continue
            item = dict(item)
            for field in ("requires", "interfaces", "formats"):
                item[field] = sequence(item.get(field)) if isinstance(item.get(field), str) else item.get(field)
                item[field] = expand(item[field])
                if item.get(field) is None:
                    item[field] = []
            if isinstance(item.get("covers"), int):
                item["covers"] = [item["covers"]]
            elif isinstance(item.get("covers"), str):
                item["covers"] = [
                    int(part) for part in re.split(r"[\s,，;；、]+", item["covers"].strip())
                    if part.strip().isdigit()
                ]
            normalized_capabilities.append(item)
        result["capabilities"] = normalized_capabilities
        final_checks = sequence(result.get("final_checks"))
        if isinstance(final_checks, list):
            normalized_checks = [
                int(item) for item in final_checks
                if isinstance(item, (int, str)) and str(item).strip().isdigit()
            ]
            # Keep the model's declared coverage truthful. The graph validator
            # owns completeness and must reject a plan whose capabilities do
            # not actually cover the requested final checks.
            result["final_checks"] = list(dict.fromkeys(normalized_checks))
        elif result.get("final_checks") is None:
            # ``final_checks`` duplicates the requirement numbers already
            # declared by capability ``covers``. Recover it only when that
            # redundant projection is mathematically unambiguous. A contract
            # gate still rejects a projection that does not match the user's
            # actual requirement count.
            covered_numbers = sorted({
                int(number)
                for item in normalized_capabilities
                for number in (item.get("covers") or [])
                if isinstance(number, int) and number > 0
            })
            if covered_numbers and all(n == i for i, n in enumerate(covered_numbers, 1)):
                result["final_checks"] = covered_numbers
    milestones = result.get("milestones")
    if isinstance(milestones, list):
        # A few compatible relays lose the opening ``[{"title": ...`` when a
        # nested lessons array is generated. The remaining lesson objects are
        # then promoted to milestone siblings and the first lesson is left as
        # ``lessons: "teaches"`` with a stray goal. Recover only this
        # unambiguous shape. The first capability is derived from the explicit
        # capability list and the lesson text is preserved. Any other drift
        # remains a hard schema failure.
        if milestones and isinstance(milestones[0], dict):
            first = dict(milestones[0])
            malformed_lessons = first.get("lessons")
            trailing_lessons = milestones[1:]
            explicit_lesson = None
            explicit_goal = first.get("goal")
            explicit_teaches = first.get("teaches")
            if isinstance(explicit_goal, str) and explicit_goal.strip() and explicit_teaches is not None:
                references = expand(sequence(explicit_teaches))
                teaches = [str(item) for item in references if str(item)] if isinstance(references, list) else []
                if len(teaches) == 1 and isinstance(result.get("capabilities"), list):
                    title = str(first.get("title") or "").strip()
                    if not title:
                        title = next(
                            (
                                str(item.get("name")).strip()
                                for item in result["capabilities"]
                                if isinstance(item, dict) and str(item.get("id")) == teaches[0]
                            ),
                            "",
                        )
                    if title:
                        explicit_lesson = {
                            "title": title,
                            "teaches": teaches,
                            "goal": explicit_goal.strip(),
                        }
            if (
                isinstance(malformed_lessons, str)
                and malformed_lessons.strip().casefold() in {"teaches", "title"}
                and isinstance(first.get("goal"), str)
                and trailing_lessons
                and all(
                    isinstance(item, dict)
                    and "title" in item
                    and "teaches" in item
                    and "goal" in item
                    and "id" not in item
                    and "deliverable" not in item
                    for item in trailing_lessons
                )
                and isinstance(result.get("capabilities"), list)
            ):
                if explicit_lesson:
                    first.pop("goal", None)
                    first.pop("teaches", None)
                    first.pop("title", None)
                    first["lessons"] = [explicit_lesson, *trailing_lessons]
                    milestones = [first]
                    result["milestones"] = milestones
                else:
                    capability_ids = [
                        str(item.get("id"))
                        for item in result["capabilities"]
                        if isinstance(item, dict) and item.get("id")
                    ]
                    taught_ids = {
                        str(item.get("teaches"))
                        for item in trailing_lessons
                        if isinstance(item, dict) and item.get("teaches")
                    }
                    missing_ids = [item for item in capability_ids if item not in taught_ids]
                    if len(missing_ids) == 1 and len(trailing_lessons) + 1 == len(capability_ids):
                        first_lesson = {
                            "title": next(
                                str(item.get("name")).strip()
                                for item in result["capabilities"]
                                if isinstance(item, dict) and str(item.get("id")) == missing_ids[0]
                            ),
                            "teaches": [missing_ids[0]],
                            "goal": first.pop("goal"),
                        }
                        first["lessons"] = [first_lesson, *trailing_lessons]
                        milestones = [first]
                        result["milestones"] = milestones
            elif explicit_lesson and (
                malformed_lessons is None
                or isinstance(malformed_lessons, str)
                or malformed_lessons == []
            ):
                first.pop("goal", None)
                first.pop("teaches", None)
                first.pop("title", None)
                first["lessons"] = [explicit_lesson]
                milestones[0] = first
                result["milestones"] = milestones
        top_lessons = result.get("lessons")
        if isinstance(top_lessons, dict):
            top_lessons = [top_lessons]
        # Some relays flatten a one-milestone plan and return its lessons at
        # the document root. Moving that explicit list back into the sole
        # milestone preserves the model's content without inventing lessons.
        if (
            len(milestones) == 1
            and isinstance(top_lessons, list)
            and top_lessons
            and isinstance(milestones[0], dict)
            and not milestones[0].get("lessons")
        ):
            milestones = [dict(milestones[0], lessons=top_lessons)]
            result["milestones"] = milestones
            result.pop("lessons", None)
        normalized_milestones = []
        capability_rows = result.get("capabilities")
        capability_ids = [
            str(item.get("id"))
            for item in capability_rows
            if isinstance(item, dict) and item.get("id")
        ] if isinstance(capability_rows, list) else []
        capability_id_set = set(capability_ids)
        for stage in milestones:
            if not isinstance(stage, dict):
                continue
            stage = dict(stage)
            stage["evidence"] = sequence(stage.get("evidence"))
            evidence = stage.get("evidence")
            if not isinstance(evidence, list):
                evidence = []
            evidence = [str(item).strip() for item in evidence if str(item).strip()]
            stage["evidence"] = list(dict.fromkeys(evidence))
            lessons = stage.get("lessons")
            lessons = sequence(lessons)
            if isinstance(lessons, dict):
                lessons = [lessons]
            if not isinstance(lessons, list):
                lessons = []
            normalized_lessons = []
            for lesson in lessons:
                if isinstance(lesson, str):
                    lesson = {"title": lesson, "goal": lesson}
                if not isinstance(lesson, dict):
                    continue
                lesson = dict(lesson)
                for field in ("teaches", "environments"):
                    lesson[field] = sequence(lesson.get(field)) if isinstance(lesson.get(field), str) else lesson.get(field)
                    lesson[field] = expand(lesson[field])
                    if lesson.get(field) is None:
                        lesson[field] = []
                teaches = lesson.get("teaches")
                if not isinstance(teaches, list):
                    teaches = []
                teaches = [str(item) for item in teaches if str(item)]
                teaches = [item for item in teaches if item in capability_id_set]
                if teaches:
                    lesson["teaches"] = teaches
                    normalized_lessons.append(lesson)
            stage["lessons"] = normalized_lessons
            normalized_milestones.append(stage)
        result["milestones"] = normalized_milestones
    return result


_PLUGIN_ALIASES = {
    "project.scaffolder": "project-scaffolder",
    "project_scaffolder": "project-scaffolder",
    "environment.orchestrator": "environment-orchestrator",
    "environment_orchestrator": "environment-orchestrator",
}


def _normalize_environment(value: dict[str, Any]) -> dict[str, Any]:
    """Keep model drift from replacing trusted environment providers."""
    row = dict(value)
    kind = row.get("kind") if row.get("kind") in {
        "web_lab", "python_runtime", "node_runtime", "data_workspace", "generic",
    } else "generic"
    row["kind"] = kind
    row.setdefault("id", normalize_key(str(row.get("name") or "environment")))
    row.setdefault("name", str(row["id"]))
    row.setdefault("purpose", f"支持{row['name']}课程实践")
    row.setdefault("runtime", "")
    row.setdefault("network", "local")
    row.setdefault("template", "workspace")
    # The two providers are fixed by Lore's runtime contract. Model supplied
    # aliases, config values and local implementation names are ignored.
    row["plugin"] = "environment-orchestrator"
    row["project_plugin"] = "project-scaffolder"
    if kind != "web_lab":
        row["template"] = "workspace"
    return row


def _normalize_project_plugins(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, str):
        value = [value]
    elif isinstance(value, dict):
        value = [value]
    if not isinstance(value, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in value:
        if isinstance(item, str):
            item = {"plugin_id": item}
        if not isinstance(item, dict):
            continue
        raw_id = str(item.get("plugin_id") or item.get("id") or "").strip()
        plugin_id = _PLUGIN_ALIASES.get(raw_id.casefold(), raw_id)
        manifest = manifest_for(plugin_id)
        if not manifest or manifest.status not in {"runtime", "scaffold_runtime"}:
            continue
        if manifest.kind not in {
            "course_planner", "environment_provider", "project_scaffolder",
            "assessment_provider", "resource_provider", "browser_bridge",
        }:
            continue
        capabilities = [
            str(cap).strip() for cap in (item.get("capabilities") or [])
            if str(cap).strip() in manifest.capabilities
        ]
        normalized.append({
            "plugin_id": plugin_id,
            "purpose": str(item.get("purpose") or f"支持课程实践的{manifest.display_name}功能").strip(),
            "scope": "course",
            "capabilities": list(dict.fromkeys(capabilities)),
            # Configuration belongs to user policy and plugin settings. It is
            # never accepted from a model course proposal.
            "config": {},
        })
    return normalized


def coerce_proposal_payload(value: Any) -> Any:
    """Normalize one-item prerequisite shape drift in capability proposals."""
    if not isinstance(value, dict):
        return value
    result = dict(value)
    candidates = result.get("capabilities")
    if isinstance(candidates, list):
        normalized = []
        for item in candidates:
            if not isinstance(item, dict):
                continue
            item = dict(item)
            prerequisites = item.get("prerequisites")
            if isinstance(prerequisites, str):
                item["prerequisites"] = [prerequisites] if prerequisites.strip() else []
            normalized.append(item)
        result["capabilities"] = normalized
    return result


def coerce_activities_payload(value: Any) -> Any:
    """Normalize common activity shape drift from OpenAI-compatible models."""
    if isinstance(value, list):
        value = {"items": value}
    if not isinstance(value, dict):
        return value
    if not any(key in value for key in ("quick", "apply", "challenge", "assessment")):
        items = value.get("items") or value.get("activities") or value.get("questions")
        if isinstance(items, dict):
            value = dict(items)
        elif isinstance(items, list):
            result: dict[str, Any] = {"assessment": None}
            choices: list[Any] = []
            for item in items:
                if not isinstance(item, dict):
                    continue
                kind = str(item.get("type") or item.get("kind") or item.get("mode") or "").casefold()
                if "apply" in kind or "result" in kind or "实操" in kind or "outputs" in item:
                    result["apply"] = item
                elif "assessment" in kind or "验收" in kind or (
                    "expected" in item and "options" not in item and "outputs" not in item
                ):
                    result["assessment"] = item
                elif "choice" in kind or "quick" in kind or "challenge" in kind or "options" in item:
                    choices.append(item)
                else:
                    choices.append(item)
            if choices:
                result["quick"] = choices[0]
            if len(choices) > 1:
                result["challenge"] = choices[1]
            value = result
    result = dict(value)

    def choice(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        item = dict(item)
        options = item.get("options")
        if isinstance(options, str):
            item["options"] = [
                part.strip() for part in re.split(r"[\r\n;；、]+", options) if part.strip()
            ]
        # A model can occasionally repeat a distractor while otherwise
        # returning a usable question. Remove only redundant options when
        # there are more than the contract minimum. This never invents an
        # answer and preserves the explicitly marked correct option. If
        # removing duplicates would leave fewer than two options, keep the
        # original payload so the strict Choice validator can reject it and
        # request a genuine model correction.
        options = item.get("options")
        correct = item.get("correct")
        if isinstance(options, list) and len(options) > 2 and isinstance(correct, int):
            normalized: dict[str, int] = {}
            kept: list[Any] = []
            correct_value = options[correct] if 0 <= correct < len(options) else None
            for index, option in enumerate(options):
                key = " ".join(str(option).split()).casefold()
                prior = normalized.get(key)
                if prior is None:
                    normalized[key] = index
                    kept.append(option)
                    continue
                # Keep the explicitly correct occurrence if a duplicate
                # happens to be marked as correct, otherwise keep the first
                # occurrence and discard the redundant later distractor.
                if index == correct and prior != correct:
                    kept[prior] = option
                    normalized[key] = index
                    continue
            if len(kept) >= 2 and len(kept) < len(options):
                item["options"] = kept
                if correct_value is not None:
                    item["correct"] = next(
                        (idx for idx, option in enumerate(kept) if option == correct_value),
                        correct,
                    )
        return item

    def result_task(item: Any) -> Any:
        if not isinstance(item, dict):
            return item
        item = dict(item)
        outputs = item.get("outputs")
        if outputs is None and any(key in item for key in ("expected", "answer", "result")):
            item["outputs"] = [{
                "name": "result",
                "meaning": "题目要求的可复核结果",
                "value": str(item.get("expected") or item.get("answer") or item.get("result")),
            }]
        elif isinstance(outputs, dict):
            item["outputs"] = [outputs]
        elif isinstance(outputs, list):
            normalized_outputs = []
            for index, output in enumerate(outputs, 1):
                if isinstance(output, str):
                    normalized_outputs.append({
                        "name": f"result_{index}",
                        "value": output,
                    })
                elif isinstance(output, dict):
                    output = dict(output)
                    output.setdefault("name", f"result_{index}")
                    if output.get("value") is None:
                        output["value"] = output.get("expected") or output.get("result") or output.get("answer")
                    normalized_outputs.append(output)
            item["outputs"] = normalized_outputs
        return item

    result["quick"] = choice(result.get("quick"))
    result["challenge"] = choice(result.get("challenge"))
    result["apply"] = result_task(result.get("apply"))
    if "assessment" not in result:
        result["assessment"] = None
    return result


def coerce_review_payload(value: Any) -> Any:
    """Normalize common review field aliases without weakening evidence checks."""
    if not isinstance(value, dict):
        return value
    rows = value.get("findings")
    if rows is None:
        rows = value.get("issues") or value.get("findings_list") or []
    if isinstance(rows, dict):
        rows = [rows]
    if not isinstance(rows, list):
        return value
    allowed = {"target", "field", "perspective", "blocking", "evidence", "issue", "fix"}
    normalized: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item = dict(row)
        aliases = {
            "quote": "evidence",
            "quoted_text": "evidence",
            "problem": "issue",
            "description": "issue",
            "suggestion": "fix",
            "recommended_fix": "fix",
            "recommendation": "fix",
        }
        for source, target in aliases.items():
            if target not in item and source in item:
                item[target] = item[source]
        target = item.get("target")
        field = item.get("field")
        valid_fields = {
            "explain": {"title", "body", "uses"},
            "example": {"title", "body", "uses"},
            "activities": {"quick", "apply", "challenge", "assessment"},
        }
        if target not in valid_fields or field not in valid_fields[target]:
            continue
        item["perspective"] = str(item.get("perspective") or "课程质量复核")
        item["blocking"] = bool(item.get("blocking", False))
        item.setdefault("evidence", "")
        item.setdefault("issue", "待复核字段存在潜在问题")
        item.setdefault("fix", "请根据证据核对并修订该字段")
        if item["blocking"] and not str(item["evidence"]).strip():
            item["blocking"] = False
        for field in ("evidence", "issue", "fix"):
            if field in item and isinstance(item[field], str):
                item[field] = item[field][:1200]
        normalized.append({key: item[key] for key in allowed if key in item})
    return {"findings": normalized}


def coerce_stage_lessons_payload(
    value: Any,
    *,
    used_titles: list[str] | None = None,
    start: int | None = None,
    allowed_covers: list[int] | None = None,
) -> Any:
    """Normalize list-shaped references in a staged lesson batch.

    OpenAI-compatible relays often serialize one-item arrays as a comma
    separated string or return capability references as ``cap.12``. These
    fields are deterministic references, so converting their shape before
    strict validation preserves the proposal while leaving dependency and
    coverage rules authoritative.
    """
    if not isinstance(value, dict):
        return value

    def sequence(item: Any) -> Any:
        if type(item) is int:
            return [item]
        if isinstance(item, dict):
            return [item]
        if not isinstance(item, str):
            return item
        raw = item.strip()
        if not raw:
            return []
        with suppress(json.JSONDecodeError):
            decoded = json.loads(raw)
            if isinstance(decoded, list):
                return decoded
        return [part.strip() for part in re.split(r"[\s,，;；、\r\n]+", raw) if part.strip()]

    def lesson_number(item: Any) -> Any:
        if isinstance(item, bool):
            return item
        if isinstance(item, int):
            return item
        text = str(item).strip()
        match = re.fullmatch(r"(?:cap\.)?(\d+)", text, re.IGNORECASE)
        return int(match.group(1)) if match else item

    lessons = value.get("lessons")
    if lessons is None and any(key in value for key in ("title", "goal", "name")):
        lessons = [value]
    if isinstance(lessons, dict):
        lessons = [lessons]
    if not isinstance(lessons, list):
        return value
    normalized = []
    for offset, row in enumerate(lessons):
        if not isinstance(row, dict):
            normalized.append(row)
            continue
        row = dict(row)
        title = str(row.get("title") or "").strip()
        inline_plugin = None
        if row.get("plugin_id") or row.get("mode"):
            inline_plugin = {
                "plugin_id": row.get("plugin_id"),
                "mode": row.get("mode"),
                "title": row.get("tool_title") or row.get("title"),
            }
            row.pop("plugin_id", None)
            row.pop("mode", None)
            row.pop("tool_title", None)
        for field in ("requires", "covers", "interfaces", "formats", "environments"):
            items = sequence(row.get(field))
            if isinstance(items, list):
                row[field] = [
                    lesson_number(item) if field in {"requires", "covers"} else str(item).strip()
                    for item in items if str(item).strip()
                ]
        if allowed_covers is not None and isinstance(row.get("covers"), list):
            allowed = set(allowed_covers)
            row["covers"] = [item for item in row["covers"] if item in allowed]
        tools = row.get("embedded_tools")
        if isinstance(tools, dict):
            tools = [tools]
        elif isinstance(tools, str):
            parsed = sequence(tools)
            tools = parsed if isinstance(parsed, list) else []
        if inline_plugin:
            tools = [*(tools if isinstance(tools, list) else []), inline_plugin]
        if isinstance(tools, list):
            normalized_tools = []
            for tool in tools:
                if not isinstance(tool, dict):
                    continue
                plugin_id = str(tool.get("plugin_id") or "").strip()
                mode = str(tool.get("mode") or "").strip()
                if not plugin_id or not mode:
                    continue
                manifest = manifest_for(plugin_id)
                if (not manifest or manifest.kind != "embedded_tool"
                        or manifest.status not in {"runtime", "scaffold_runtime"}
                        or mode not in manifest.embedded_surfaces):
                    continue
                tool_id = str(tool.get("id") or f"{plugin_id}-{mode}").strip()
                normalized_tools.append({
                    "id": normalize_key(tool_id),
                    "plugin_id": normalize_key(plugin_id),
                    "mode": mode,
                    "title": str(tool.get("title") or f"{plugin_id} {mode}").strip(),
                })
            row["embedded_tools"] = normalized_tools
        normalized.append(row)
    # StageLessons is intentionally a batch-only schema. Providers sometimes
    # echo project-level interfaces, formats or environments beside lessons.
    # Those values are already frozen in the roadmap and must not be allowed
    # to override the approved project contract.
    return {"lessons": normalized}


def coerce_section_payload(value: Any) -> Any:
    """Improve paragraph layout without changing fenced code or navigation."""
    if not isinstance(value, dict):
        return value
    value = dict(value)
    if not isinstance(value.get("body"), str):
        candidates = [
            str(item) for key, item in value.items()
            if key not in {"title", "uses"} and isinstance(item, str) and item.strip()
        ]
        if candidates:
            value["body"] = max(candidates, key=len)
    if not isinstance(value.get("body"), str):
        return value
    body = value["body"]
    if "```" in body or "~~~" in body:
        return value
    paragraphs = re.split(r"\n[ \t]*\n", body)
    normalized: list[str] = []
    for paragraph in paragraphs:
        compact = " ".join(paragraph.split())
        if len(compact) <= 480:
            normalized.append(compact)
            continue
        pieces = [item.strip() for item in re.split(r"(?<=[。！？.!?；;])\s*", compact) if item.strip()]
        current = ""
        for piece in pieces:
            while len(piece) > 440:
                if current:
                    normalized.append(current)
                    current = ""
                normalized.append(piece[:440])
                piece = piece[440:].lstrip()
            if not piece:
                continue
            candidate = f"{current} {piece}".strip()
            if current and len(candidate) > 440:
                normalized.append(current)
                current = piece
            else:
                current = candidate
        if current:
            normalized.append(current)
    return {**value, "body": "\n\n".join(normalized)}


def coerce_roadmap_payload(value: Any) -> Any:
    """Normalize project resource lists in the long-course roadmap."""
    if not isinstance(value, dict):
        return value
    result = dict(value)
    project = result.get("project")
    if not isinstance(project, dict):
        return result
    project = dict(project)
    for field in ("interfaces", "formats"):
        rows = project.get(field)
        if isinstance(rows, dict):
            rows = [rows]
        if not isinstance(rows, list):
            continue
        normalized = []
        for row in rows:
            if isinstance(row, dict):
                row = dict(row)
                if field == "formats" and isinstance(row.get("fields"), str):
                    row["fields"] = [row["fields"]]
            normalized.append(row)
        project[field] = normalized
    environments = project.get("environments")
    if isinstance(environments, str):
        environments = [environments]
    if isinstance(environments, dict):
        environments = [environments]
    if not isinstance(environments, list):
        environments = []
    normalized_environments = []
    for index, row in enumerate(environments, 1):
        if isinstance(row, str):
            label = row.strip()
            if not label:
                continue
            key = normalize_key(label)
            lowered = label.casefold()
            kind = (
                "web_lab" if any(token in lowered for token in ("web", "网页", "靶场"))
                else "python_runtime" if "python" in lowered
                else "node_runtime" if "node" in lowered or "javascript" in lowered
                else "data_workspace" if any(token in lowered for token in ("data", "数据", "csv"))
                else "generic"
            )
            row = {
                "id": key,
                "name": label,
                "kind": kind,
                "purpose": f"支持{label}课程实践",
                "runtime": "python" if kind == "python_runtime" else "",
            }
        if isinstance(row, dict):
            row = _normalize_environment(row)
            row.setdefault("id", normalize_key(str(row.get("name") or f"environment-{index}")))
            row.setdefault("name", str(row["id"]))
            row.setdefault("kind", "generic")
            row.setdefault("purpose", f"支持{row['name']}课程实践")
            row.setdefault("runtime", "")
            normalized_environments.append(row)
    project["environments"] = normalized_environments
    project["plugins"] = _normalize_project_plugins(project.get("plugins"))
    result["project"] = project
    stages = result.get("stages")
    if isinstance(stages, list):
        normalized_stages = []
        for stage in stages:
            if not isinstance(stage, dict):
                normalized_stages.append(stage)
                continue
            stage = dict(stage)
            for field in ("evidence", "covers"):
                items = stage.get(field)
                if isinstance(items, str):
                    if field == "covers":
                        parts = [part.strip() for part in re.split(r"[,，、\s]+", items) if part.strip()]
                        items = [int(part) if part.isdecimal() and len(part) <= 3 else part for part in parts]
                    else:
                        items = [items]
                elif type(items) is int and field == "covers":
                    items = [items]
                stage[field] = items
            normalized_stages.append(stage)
        result["stages"] = normalized_stages
    return result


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


EnvironmentKind = Literal[
    "web_lab", "python_runtime", "node_runtime", "sql_runtime",
    "notebook", "data_workspace", "image_workspace", "simulation", "generic",
]
EnvironmentNetwork = Literal["none", "local", "restricted", "internet"]


class EnvironmentSpec(Fact):
    """A declarative course environment. Runtime plugins own execution."""

    id: Key
    name: Text
    kind: EnvironmentKind = "generic"
    purpose: Text
    runtime: str = ""
    entry_path: str | None = Field(default=None, max_length=512)
    entry_url: str | None = Field(default=None, max_length=2048)
    setup: list[Text] = Field(default_factory=list, max_length=12)
    verify: list[Text] = Field(default_factory=list, max_length=12)
    cleanup: list[Text] = Field(default_factory=list, max_length=12)
    network: EnvironmentNetwork = "local"
    resources: dict[str, str] = Field(default_factory=dict)
    plugin: str = "environment-orchestrator"
    project_plugin: str = "project-scaffolder"
    template: Literal["workspace", "web_request", "web_access_control", "web_forms"] = "workspace"

    @model_validator(mode="after")
    def registered_providers(self, info: ValidationInfo) -> Self:
        for plugin_id, kind in ((self.plugin, "environment_provider"), (self.project_plugin, "project_scaffolder")):
            if (info.context or {}).get("stored"):
                continue
            manifest = manifest_for(plugin_id)
            if not manifest or manifest.kind != kind or self.kind not in manifest.supported_environment_kinds:
                raise ValueError(f"插件 {plugin_id} 不支持 {self.kind} 类型的课程环境")
        if self.network not in {"none", "local"}:
            raise ValueError("课程环境只支持本地网络")
        if self.template != "workspace" and self.kind != "web_lab":
            raise ValueError("网页项目模板仅可用于 web_lab")
        return self


class ProjectContract(Fact):
    files: list[Text] = Field(default_factory=list)
    interfaces: list[Interface] = Field(default_factory=list)
    formats: list[Format] = Field(default_factory=list)
    environments: list[EnvironmentSpec] = Field(default_factory=list, max_length=24)
    plugins: list[PluginUse] = Field(default_factory=list, max_length=16)

    @model_validator(mode="after")
    def registered_plugins(self, info: ValidationInfo) -> Self:
        for use in self.plugins:
            if use.scope != "course":
                raise ValueError("课程项目只能声明 course 范围插件")
            if not (info.context or {}).get("stored"):
                validate_plugin_use(use)
        return self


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
    environments: list[Key] = Field(default_factory=list, max_length=24)
    embedded_tools: list[EmbeddedPlugin] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def distinct_teaches(self, info: ValidationInfo) -> Self:
        if len(set(self.teaches)) != len(self.teaches):
            raise ValueError(f"{self.title} 重复教授能力")
        indexed(self.embedded_tools)
        if not (info.context or {}).get("stored"):
            for tool in self.embedded_tools:
                validate_embedded_plugin(tool)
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
    # course-compiler.3 remains readable so existing courses and progress can
    # be opened while new plans are written with the current schema.
    version: Literal["course-compiler.3", "course-compiler.4"] = VERSION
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
        environments = indexed(plan.project.environments)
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
                if unknown := set(lesson.environments) - environments.keys():
                    raise ValueError(f"{lesson.title} 引用未知课程环境 {sorted(unknown)}")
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
                result.append(dict(id=key, sequence=seq, milestone_id=stage.id, title=lesson.title,
                                   goal=lesson.goal, teaches=lesson.teaches, requires=requires,
                                   environments=lesson.environments, embedded_tools=lesson.embedded_tools,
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
                        practice=task["task"] if task else "；".join(c.evidence for c in caps), status="未开始",
                        environments=row.get("environments") or [],
                        embedded_tools=[tool.model_dump(mode="json") for tool in row.get("embedded_tools", [])])
            node["milestone_id"] = row["milestone_id"]
            node["stage_index"] = next(
                (stage_index for stage_index, stage in enumerate(self.plan.milestones, 1)
                 if stage.id == row["milestone_id"]), 1,
            )
            if enriched:
                node.update(checkpoint=task, teaches=row["teaches"], requires=row["requires"])
            nodes.append(node)
            edges.extend({"from": p, "to": row["id"], "reason": "前置能力"} for p in row["prerequisites"])
        # Keep the dependency graph sparse. Stage checkpoints are represented
        # by their own checkpoint payload and milestone metadata, rather than
        # by synthetic edges to every historical lesson.
        relations = [
            {"from": edge["from"], "to": edge["to"], "kind": "required",
             "reason": edge["reason"]}
            for edge in edges
        ]
        for node in nodes:
            if node.get("checkpoint"):
                relations.append({"from": node["milestone_id"], "to": node["id"],
                                  "kind": "coverage", "reason": "阶段验收覆盖"})
        return {"nodes": nodes, "edges": edges, "relations": relations}

    def coherence_report(self, outlines: list[dict] | None = None) -> dict:
        """Build a deterministic long-course throughline report."""
        rows = outlines if outlines is not None else self.outlines()
        cards = indexed(self.plan.capabilities)
        taught: set[str] = set()
        checks: list[dict[str, Any]] = []
        stage_checks: list[dict[str, Any]] = []
        previous_stage: str | None = None
        for row in rows:
            missing = [key for key in row["requires"] if key not in taught]
            stage_index = next(
                (number for number, stage in enumerate(self.plan.milestones, 1)
                 if stage.id == row["milestone_id"]), 1,
            )
            checks.append({
                "id": row["id"],
                "milestone_id": row["milestone_id"],
                "title": row["title"],
                "stage_index": stage_index,
                "teaches": [cards[key].name for key in row["teaches"]],
                "requires": [cards[key].name for key in row["requires"]],
                "missing_prerequisites": [cards[key].name for key in missing],
                "checkpoint": bool(row["checkpoint"]),
                "status": "ok" if not missing else "needs_review",
            })
            taught.update(row["teaches"])
            if previous_stage != row["milestone_id"]:
                prior_lessons = [item for item in rows if item["milestone_id"] == previous_stage] if previous_stage else []
                stage_checks.append({
                    "id": row["milestone_id"],
                    "index": stage_index,
                    "first_lesson": row["id"],
                    "prior_stage": previous_stage,
                    "deliverable": next(stage.deliverable for stage in self.plan.milestones
                                        if stage.id == row["milestone_id"]),
                    "has_transition": not previous_stage or bool(
                        set(row["requires"]).intersection(key for item in prior_lessons for key in item["teaches"])
                    ),
                })
                previous_stage = row["milestone_id"]
        milestones = [
            {
                "id": stage.id,
                "index": index,
                "deliverable": stage.deliverable,
                "lesson_ids": [row["id"] for row in rows if row["milestone_id"] == stage.id],
            }
            for index, stage in enumerate(self.plan.milestones, 1)
        ]
        warnings = [
            f'{item["title"]} 缺少前置能力：{"、".join(item["missing_prerequisites"])}'
            for item in checks if item["missing_prerequisites"]
        ]
        warnings.extend(
            f'{item["id"]} 缺少上一阶段到本阶段的明确衔接'
            for item in stage_checks if not item["has_transition"]
        )
        opportunities = len(checks) + max(0, len(stage_checks) - 1)
        score = round(100 * (1 - len(warnings) / opportunities), 1) if opportunities else 0
        return {
            "lesson_count": len(rows),
            "milestone_count": len(self.plan.milestones),
            "milestones": milestones,
            "stage_checks": stage_checks,
            "checks": checks,
            "warnings": warnings,
            "score": score,
            "coverage": {
                "capabilities": len(taught),
                "interfaces": sorted({interface for card in cards.values() for interface in card.interfaces}),
                "formats": sorted({format_id for card in cards.values() for format_id in card.formats}),
                "checkpoints": sum(bool(row["checkpoint"]) for row in rows),
            },
            "passed": not warnings and taught == set(cards),
        }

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
                    environments=[environment for environment in project.environments
                                  if environment.id in row.get("environments", [])],
                    previous=[dict(id=r["id"], goal=r["goal"], taught=[cards[c].name for c in r["teaches"]])
                              for r in rows[max(0, index-3):index-1]],
                    project=dict(files=project.files,
                                 interfaces=[i for i in project.interfaces if any(i.id in c.interfaces for c in selected)],
                                 formats=[f for f in project.formats if any(f.id in c.formats for c in selected)],
                                 environments=[environment for environment in project.environments
                                               if environment.id in row.get("environments", [])]))
        from .course_templates import select
        scope["template"] = select(scope).context()
        return scope


@lru_cache(maxsize=32)
def _parse(raw: bytes) -> CourseFacts:
    return CourseFacts.model_validate_json(raw, context={"stored": True})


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


