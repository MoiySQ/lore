"""Deterministic authenticity checks for generated courseware.

Models can write fluent lessons that promise sample binaries, debugger symbols,
virtual machines, or omit part of a required procedure.  These checks are
deliberately independent of model judgement: they compare claims against the
files and environment kinds the compiler can actually deliver.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable

MANAGED_KINDS = {"web_lab", "python_runtime", "node_runtime"}
STATIC_KINDS = {"data_workspace"}
EXTERNAL_KINDS = {"external", "generic"}

# Tools/systems Lore cannot install or boot for a managed environment.
EXTERNAL_MARKERS = (
    "windbg", "虚拟机", "vmware", "virtualbox", "hyper-v", "wsl", "docker",
    "kubernetes", "k8s", "wireshark", "ida pro", "ghidra", "x64dbg",
    "ollydbg", "ollama", "cuda", "gpu", "wdk", "内核驱动", "驱动样本",
    "驱动程序", "测试签名", "内核调试器",
)

_CLAIM_RE = re.compile(r"(?:课程|随课|本课)(?:已)?(?:提供|附带|随附|发放)(?:了)?[^。；;\n]{0,60}")
_UNDELIVERABLE_RE = re.compile(
    r"虚拟机|镜像|调试器|windbg|ida\s*pro|ghidra|驱动样本|内核驱动|驱动程序|测试签名|\.sys\b|\.pdb\b|符号",
    re.IGNORECASE,
)
_MATERIAL_RE = re.compile(
    r"样本|文件|脚本|日志|数据|源码|代码|配置|符号|镜像|虚拟机|调试器|驱动|工具|材料|资料|程序|清单|表格|"
    r"\.(?:txt|log|csv|json|ya?ml|py|js|md|pcap|sys|pdb|exe|dll)\b",
    re.IGNORECASE,
)
_PLACEHOLDER_RES = (
    re.compile(
        r"(?:其余|剩余|其他|另外)[^。\n]{0,24}(?:阶段|步骤|环节|要点|部分)"
        r"[^。\n]{0,40}(?:课程|样本|上文|后文|另行)[^。\n]{0,12}(?:定义|约定|说明|确认)"
    ),
    re.compile(
        r"(?:按|由|见|参考|根据)(?:课程|样本|教材|上文)[^。\n]{0,20}"
        r"(?:定义|约定|说明)[^。\n]{0,12}(?:确认|补齐|补全|完成|执行)"
    ),
    re.compile(r"课程定义的(?:其余|其他|剩余)"),
    re.compile(r"(?:其余|剩余|其他)[^。\n]{0,16}(?:由|按|见|参考)[^。\n]{0,12}(?:课程|样本)[^。\n]{0,12}(?:定义|约定|说明)"),
)
_COUNT_RE = re.compile(
    r"([一二两三四五六七八九十百零〇\d]+)\s*个?\s*(阶段|步骤|环节|要点|部分)"
    r"(?:\s*(?:可概括为|包括|依次为|分别是|分为|概括为)\s*[：:]?|\s*[：:])\s*"
    # Only an explicit colon or enumeration verb introduces a list.  Without
    # this, ordinary prose such as “拆成三部分；本课要做的……” captured the
    # following clause and reported a bogus count mismatch, which also made
    # deterministic lesson revisions loop forever against a flawless section.
    r"([^。！？；;\n]{0,200})"
)
_NUMBER = {"零": 0, "〇": 0, "一": 1, "二": 2, "两": 2, "三": 3, "四": 4,
           "五": 5, "六": 6, "七": 7, "八": 8, "九": 9}


def _parse_count(raw: str) -> int | None:
    raw = raw.strip()
    if raw.isdigit():
        return int(raw)
    if not raw or any(ch not in _NUMBER and ch not in "十百" for ch in raw):
        return None
    total, current = 0, 0
    for ch in raw:
        if ch in _NUMBER:
            current = _NUMBER[ch]
        elif ch == "十":
            total += (current or 1) * 10
            current = 0
        elif ch == "百":
            total += (current or 1) * 100
            current = 0
    return total + current


def _strip_parentheticals(text: str) -> str:
    previous = None
    while previous != text:
        previous = text
        text = re.sub(r"（[^（）]*）|\([^()]*\)", "", text)
    return text


def _listed_count(text: str) -> int:
    tail = text
    if "：" in tail or ":" in tail:
        tail = re.split(r"[：:]", tail, maxsplit=1)[1]
    tail = _strip_parentheticals(tail)
    parts = [part.strip() for part in re.split(r"[、；;]|->|→|—>", tail) if part.strip()]
    if len(parts) <= 1:
        parts = [part.strip() for part in re.split(r"[，,]", tail) if part.strip()]
    return len([part for part in parts if re.search(r"[\w\u4e00-\u9fff]", part)])


def text_issues(text: str) -> list[dict[str, str]]:
    """Return exact-excerpt authenticity findings for one field."""
    found: list[dict[str, str]] = []
    value = str(text or "")
    if not value.strip():
        return found
    seen: set[str] = set()
    for pattern in _PLACEHOLDER_RES:
        for match in pattern.finditer(value):
            snippet = match.group(0)[:160]
            key = "p:" + snippet
            if key in seen:
                continue
            seen.add(key)
            found.append({
                "evidence": snippet,
                "issue": "用“其余按课程/样本定义”等占位表述替代了必要步骤，学员无法据此复现",
                "fix": "把被省略的步骤、阶段或定义全部写出：列出每个名称、作用与判定依据；不得再用“其余按课程定义确认”之类的说法。",
            })
    for match in _COUNT_RE.finditer(value):
        expected = _parse_count(match.group(1))
        if expected is None or expected < 3:
            continue
        listed = _listed_count(match.group(3))
        if 2 <= listed <= 12 and listed != expected:
            snippet = match.group(0)[:160]
            key = "c:" + snippet
            if key in seen:
                continue
            seen.add(key)
            found.append({
                "evidence": snippet,
                "issue": f"声称有 {expected} 个{match.group(2)}，但实际只列出 {listed} 个",
                "fix": f"补全全部 {expected} 个{match.group(2)}并逐项写明名称与作用；或把数量改为实际列出的 {listed} 个，确保数量与清单一致。",
            })
    return found


def claim_issues(text: str, lab_files: Iterable[str]) -> list[dict[str, str]]:
    """Compare “课程提供 …” promises with files actually shipped with the lesson."""
    files = {str(name).replace("\\", "/") for name in lab_files}
    found: list[dict[str, str]] = []
    value = str(text or "")
    for match in _CLAIM_RE.finditer(value):
        snippet = match.group(0)[:160]
        prefix = value[max(0, match.start() - 18):match.start()]
        if re.search(
            r"(?:不代表|不是|并非|不意味着|没有|并未|未|不会|不提供|不能声称)[^。；;\n]{0,6}$|不$",
            prefix,
        ):
            # “这不代表课程发放了样本”“课程不随课发放样例文件”等否定句是诚实声明，不是材料承诺。
            continue
        if not _MATERIAL_RE.search(snippet):
            # “课程提供了清晰的学习路径”之类的普通表述不是材料声明。
            continue
        if not files:
            found.append({
                "evidence": snippet,
                "issue": "声称课程提供随课材料，但本课没有任何随课文件",
                "fix": "不要声称课程提供样本、符号、虚拟机等未随课发放的材料；改为“需自备”并把前置条件写入环境的 setup，或只使用题面输入中真实给出的数据。",
            })
            continue
        if _UNDELIVERABLE_RE.search(snippet):
            # 随课文件只允许文本，永远不可能是驱动二进制、调试符号或虚拟机。
            found.append({
                "evidence": snippet,
                "issue": "课程随课文件无法包含驱动样本、调试符号、调试器或虚拟机，但正文声称课程提供",
                "fix": "改为“样本/符号/调试器需自备”，并把获取与核对的步骤写入 external 环境的 setup 和 verify；随课文件只保留可文本化的说明或脚本。",
            })
    return found


def _field_texts(target: str, value: Any, prefix: str = "") -> list[tuple[str, str, str]]:
    """Yield (target, field, text) for all string leaves in an object."""
    if hasattr(value, "model_dump"):
        value = value.model_dump(mode="json")
    out: list[tuple[str, str, str]] = []
    if isinstance(value, str):
        out.append((target, prefix or "body", value))
    elif isinstance(value, dict):
        for key, item in value.items():
            out.extend(_field_texts(target, item, f"{prefix}.{key}" if prefix else str(key)))
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            out.extend(_field_texts(target, item, f"{prefix}[{index}]" if prefix else str(index)))
    return out


def _repair_field(target: str, field: str) -> str:
    if target in {"explain", "example"}:
        return "body"
    for allowed in ("apply", "quick", "challenge", "assessment"):
        if field == allowed or field.startswith(allowed + "."):
            return allowed
    return "apply"


def audit_objects(scope: dict, objects: dict[str, Any], lab_files: Iterable[str]) -> list[dict[str, str]]:
    """Audit the structured lesson objects before review/compilation."""
    files = set(lab_files)
    issues: list[dict[str, str]] = []
    for target in ("explain", "example", "activities"):
        value = objects.get(target)
        if value is None:
            continue
        for _target, field, text in _field_texts(target, value):
            for problem in text_issues(text):
                issues.append({
                    "target": target, "field": _repair_field(target, field), **problem,
                })
            for problem in claim_issues(text, files):
                issues.append({
                    "target": target, "field": _repair_field(target, field), **problem,
                })
    return issues


def environment_issues(environments: Iterable[Any], text: str = "") -> list[dict[str, str]]:
    """Find managed environments that promise tools Lore cannot run, or
    external environments missing preparation/verification steps."""
    issues: list[dict[str, str]] = []
    lowered = str(text or "").casefold()
    for env in environments:
        data = env.model_dump(mode="json") if hasattr(env, "model_dump") else dict(env)
        kind = str(data.get("kind") or "external").strip().lower()
        name = str(data.get("name") or data.get("id") or "课程环境")
        env_text = " ".join([
            name, str(data.get("purpose") or ""), str(data.get("runtime") or ""),
            " ".join(map(str, data.get("setup") or [])),
            " ".join(map(str, data.get("verify") or [])),
            " ".join(map(str, data.get("cleanup") or [])),
        ]).casefold()
        if kind in EXTERNAL_KINDS:
            setup = [str(item).strip() for item in (data.get("setup") or []) if str(item).strip()]
            verify = [str(item).strip() for item in (data.get("verify") or []) if str(item).strip()]
            if not setup or not verify:
                issues.append({
                    "target": "environment", "field": "setup",
                    "evidence": name,
                    "issue": f"外部环境“{name}”没有写清学员需自备的前置条件或验证方式",
                    "fix": "在环境声明中补充具体的前置条件（版本、安装项、管理员权限/驱动签名要求）与可观察的验收步骤。",
                })
            marker = next((m for m in EXTERNAL_MARKERS if m in env_text), None)
            if marker and (not setup or not verify):
                # Already reported; keep marker quiet but explicit.
                pass
            continue
        if kind in MANAGED_KINDS or kind in STATIC_KINDS:
            marker = next((m for m in EXTERNAL_MARKERS if m.casefold() in env_text), None)
            if marker:
                issues.append({
                    "target": "environment", "field": "kind",
                    "evidence": f"{name}（{kind}）要求 {marker}",
                    "issue": f"环境“{name}”声明为 {kind}，但依赖 {marker} 等 Lore 无法安装/启动的外部工具或系统",
                    "fix": f"把该环境声明为 external，并在 setup 写明 {marker} 的前置条件与自备要求；或改用已声明托管环境实际支持的操作。",
                })
    if text:
        for marker in EXTERNAL_MARKERS:
            if marker.casefold() in lowered:
                # Only report when a managed environment exists and none is external.
                managed = [e for e in environments if _kind_of(e) in MANAGED_KINDS | STATIC_KINDS]
                external = [e for e in environments if _kind_of(e) in EXTERNAL_KINDS]
                if managed and not external:
                    issues.append({
                        "target": "environment", "field": "kind",
                        "evidence": marker,
                        "issue": f"课件要求 {marker} 等外部工具，但本课只声明了托管环境",
                        "fix": "把环境声明改为 external 并写清前置条件，或把任务改写为托管环境内可完成的操作。",
                    })
                    break
    return issues


def _kind_of(env: Any) -> str:
    data = env.model_dump(mode="json") if hasattr(env, "model_dump") else dict(env)
    kind = str(data.get("kind") or "external").strip().lower()
    aliases = {"python": "python_runtime", "web": "web_lab", "workspace": "external",
               "shell": "external", "local": "external", "terminal": "external"}
    return aliases.get(kind, kind)


def outline_issues(outline: Any, contract: Any = None) -> list[dict[str, Any]]:
    """Deterministic precheck for an outline returned by reverse_outline."""
    data = outline.model_dump(mode="json") if hasattr(outline, "model_dump") else dict(outline)
    lessons = data.get("lessons") or []
    envs = data.get("environments") or []
    issues: list[dict[str, Any]] = []
    parts: list[str] = []
    for row in lessons:
        for key in ("title", "demo", "practice", "evidence", "recover"):
            value = row.get(key) if isinstance(row, dict) else getattr(row, key, "")
            if isinstance(value, (list, tuple)):
                parts.extend(str(item or "") for item in value)
            else:
                parts.append(str(value or ""))
    all_lesson_text = " ".join(parts)
    for env_problem in environment_issues(envs, all_lesson_text):
        if env_problem.get("field") == "kind":
            issues.append({"category": "environment", "evidence": env_problem["evidence"][:390],
                           "suggestion": env_problem["fix"][:390], "lessons": []})
    for row in lessons:
        if not isinstance(row, dict):
            row = row.model_dump(mode="json")
        n = int(row.get("n") or row.get("sequence") or 0)
        for key in ("title", "demo", "practice", "evidence", "recover"):
            text = str(row.get(key) or "")
            for problem in text_issues(text):
                issues.append({"category": "requirements", "evidence": problem["evidence"][:390],
                               "suggestion": problem["fix"][:390], "lessons": [n] if n else []})
            for claim in claim_issues(text, ()):
                if _UNDELIVERABLE_RE.search(claim["evidence"]):
                    issues.append({"category": "environment", "evidence": claim["evidence"][:390],
                                   "suggestion": claim["fix"][:390], "lessons": [n] if n else []})
    # Deduplicate while keeping lesson numbers.
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    for item in issues:
        key = (item["category"], item["evidence"])
        if key in merged:
            merged[key]["lessons"] = sorted(set(merged[key]["lessons"]) | set(item["lessons"]))
        else:
            merged[key] = {**item, "lessons": list(item["lessons"])}
    return list(merged.values())


def _lab_files_in(base: Path, index: int) -> set[str]:
    root = base / "lab" / f"{index:04d}-stage"
    if not root.is_dir():
        return set()
    files = set()
    for path in root.rglob("*"):
        if path.is_file() and path.name.casefold() != "readme.md":
            files.add(path.relative_to(root).as_posix())
    return files


def audit_publication(base: Path, facts: Any, index: int, lesson: Path, quiz: Path) -> list[dict[str, str]]:
    """Publish-time authenticity gate on compiled files and lab directory."""
    del quiz
    problems: list[dict[str, str]] = []
    try:
        text = lesson.read_text(encoding="utf-8")
    except OSError:
        return problems
    for problem in text_issues(text):
        problems.append({"message": f"课件存在占位或数量不一致：{problem['issue']}", "path": str(lesson)})
    files = _lab_files_in(base, index)
    spec_path = base / "specs" / f"{lesson.stem}.json"
    try:
        import json
        spec = json.loads(spec_path.read_text(encoding="utf-8")) if spec_path.is_file() else {}
        declared = spec.get("lab_files", {}) if isinstance(spec, dict) else {}
        if isinstance(declared, dict):
            for name in declared:
                if name not in files:
                    problems.append({"message": f"随课文件缺失：{name}", "path": str(lesson)})
            files |= set(declared)
    except (OSError, ValueError):
        pass
    for problem in claim_issues(text, files):
        problems.append({"message": f"随课材料声明不实：{problem['issue']}", "path": str(lesson)})
    rows = facts.outlines() if hasattr(facts, "outlines") else []
    row = rows[index - 1] if 0 < index <= len(rows) else {}
    envs = []
    for env in facts.plan.project.environments if hasattr(facts, "plan") else []:
        if env.id in (row.get("environments") or []):
            envs.append(env)
    for problem in environment_issues(envs, text):
        problems.append({"message": f"环境声明不真实：{problem['issue']}", "path": str(lesson)})
    return problems
