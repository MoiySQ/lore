"""Reconstruct lesson files from a complete demonstration without running it."""
from __future__ import annotations

import ast
import re


def python_blocks(markdown: str) -> list[str]:
    if "```" not in markdown:
        return [markdown] if markdown.strip() else []
    return re.findall(r"(?im)^```(?:python|py)[ \t]*\r?\n(.*?)^```[ \t]*\r?$", markdown, re.S)


def fenced_python_blocks(markdown: str) -> list[str]:
    """Return executable Python blocks without treating lesson prose as code."""
    if "```" not in markdown:
        return []
    return re.findall(r"(?im)^```(?:python|py)[ \t]*\r?\n(.*?)^```[ \t]*\r?$", markdown, re.S)


def workspace_variants(row):
    """Return the primary workspace and any explicitly supplied alternatives.

    A lesson can demonstrate more than one input condition.  Keeping those
    materials as named variants prevents the lesson prose from referring to a
    file that the executable workspace never supplied.
    """
    workspace = row.get("workspace") if isinstance(row, dict) else None
    if not isinstance(workspace, dict):
        return []
    primary = {key: workspace.get(key) for key in ("input", "text", "stdout", "report")}
    primary["id"] = str(workspace.get("id") or "primary")
    result = [primary]
    variants = workspace.get("variants", [])
    if variants is None:
        variants = []
    if not isinstance(variants, list):
        return result
    for index, variant in enumerate(variants, 1):
        if not isinstance(variant, dict):
            result.append({"id": f"variant-{index}", "_invalid": "工作区 variants 必须是对象"})
            continue
        item = {key: variant.get(key) for key in ("input", "text", "stdout", "report")}
        item["id"] = str(variant.get("id") or variant.get("label") or f"variant-{index}")
        result.append(item)
    return result


def project_snapshot(rows, snapshot=None):
    if not rows:
        return {}
    row = rows[-1]
    snapshot = snapshot if snapshot is not None else row.get("workspace")
    if not isinstance(snapshot, dict):
        return {}
    blocks = fenced_python_blocks(row.get("demo", ""))
    return {**snapshot, "main.py": blocks[-1] if blocks else "", "source": row["id"]}


def _line_facts(text):
    """Use Python's file-iteration semantics for deterministic line facts."""
    lines = str(text).splitlines()
    bad = [
        number for number, line in enumerate(lines, 1)
        if "\t" in line or not line.strip()
    ]
    return {
        "total": len(lines),
        "bad": bad,
        "valid": len(lines) - len(bad),
    }


def _numbers(value):
    return [int(item) for item in re.findall(r"\d+", value)]


def _claim_sections(text, variants):
    """Associate explicit multi-input prose with named workspace variants."""
    if len(variants) <= 1:
        return [(variants[0] if variants else None, text)]

    def normalized(value):
        return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", "", str(value or "").casefold())

    def marker_variant(section, marker_text):
        """Pick the variant a boundary marker refers to, by name then by content."""
        marker = marker_text.casefold()
        bad_marker = "全是坏行" in marker_text or "全坏行" in marker_text
        good_marker = "无坏行" in marker_text or "全普通" in marker_text
        if not bad_marker and not good_marker:
            return None
        for item in variants:
            if item.get("_invalid"):
                continue
            ident = normalized(item.get("id"))
            if bad_marker and (
                "allbad" in ident or "badonly" in ident or "allbad" in ident
                or "全坏" in str(item.get("id") or "")
            ):
                return item
            if good_marker and (
                "allgood" in ident or "nobad" in ident or "clean" in ident
                or "全普通" in str(item.get("id") or "")
            ):
                return item
        # Generic ids ("v1", "边界二") still work: the marker describes the
        # input condition, which the workspace material itself decides.
        for item in variants:
            if not isinstance(item.get("text"), str):
                continue
            facts = _line_facts(item["text"])
            if bad_marker and facts["total"] and facts["valid"] == 0:
                return item
            if good_marker and facts["bad"] == []:
                return item
        return None

    hits = []
    for marker in re.finditer(r"无坏行|全是坏行|全坏行|全普通", text):
        if not any(marker.start() < hit[1] for hit in hits if hit[0] <= marker.start()):
            hits.append((marker.start(), marker.end(), marker.group()))
    # Models also introduce boundary materials by their variant/file name
    # ("先做第一份 clean.txt ... 再做第二份 allbad.txt ...").  Every mention
    # starts a section owned by that variant, so its declared output and line
    # claims are compared with that variant rather than the primary workspace.
    for item in variants:
        names = [str(item.get("id") or "").strip()]
        for name in names:
            if not name or name.casefold() == "primary":
                continue
            for marker in re.finditer(
                r"(?<![A-Za-z0-9_])" + re.escape(name) + r"(?![A-Za-z0-9_])",
                text,
                re.I,
            ):
                if any(hit[0] <= marker.start() < hit[1] for hit in hits):
                    continue
                hits.append((marker.start(), marker.end(), name))
    if not hits:
        return [(variants[0], text)]
    hits.sort(key=lambda hit: hit[0])
    sections = []
    for index, (start, _end, marker_text) in enumerate(hits):
        end = hits[index + 1][0] if index + 1 < len(hits) else len(text)
        section = text[start:end]
        selected = next((
            item for item in variants
            if item["id"].casefold() == marker_text.casefold()
            or str(item.get("input") or "").casefold() == marker_text.casefold()
            or (marker_text.casefold() not in {"无坏行", "全是坏行", "全坏行", "全普通"}
                and normalized(item["id"]) == normalized(marker_text))
        ), None)
        if selected is None:
            selected = next((
                item for item in variants
                if len(normalized(item["id"])) >= 3 and normalized(item["id"]) in normalized(section)
            ), None)
        if selected is None:
            selected = marker_variant(section, marker_text)
        if selected is not None:
            sections.append((selected, section))
    return sections or [(variants[0], text)]


def _declared_output_blocks(text):
    """Extract terminal-output fences from prose without treating input data as output.

    Input examples are also commonly fenced as ``text``.  The surrounding
    marker is therefore part of the contract.  A model must explicitly label
    the block as terminal output before it can be compared with workspace
    stdout.
    """
    marker = (
        r"(?:终端(?:显示|输出)|运行结果|程序输出|输出(?:如下|为|是)?|"
        r"结果(?:如下|为|是)?)"
    )
    pattern = re.compile(
        # The opening fence must carry an output language tag.  A bare
        # ```python ... ``` block followed by prose contains a closing fence
        # that would otherwise be mistaken for the opening fence of the
        # terminal output, swallowing the prose and the next fence.
        marker + r"[\s\S]{0,360}?^[ \t]*```(?:text|txt|console|output|plaintext)[ \t]*\r?\n"
        r"(.*?)^```[ \t]*\r?$",
        re.IGNORECASE | re.MULTILINE | re.DOTALL,
    )
    return [block.replace("\r\n", "\n").replace("\r", "\n") for block in pattern.findall(text)]


_COMMAND_LINE = re.compile(
    r"^\s*(?:(?:PS\s+[^>\r\n]*>|[\w.-]+@[\w.-]+:[^$#]*[$#]|[A-Za-z]:\\[^>\r\n]*>)\s*)?"
    r"(?:python3?(?:\.exe)?|py(?:\.exe)?)\s+(?:-u\s+)?[^\r\n]+$",
    re.IGNORECASE,
)


def _strip_leading_command_line(declared):
    """Drop a shell invocation echoed before the program's own stdout.

    Lessons commonly show ``python main.py`` followed by the terminal output in
    the same fence.  Workspace stdout is the program output only, so the
    invocation line is presentation, not a contradiction.  Only a single
    leading command line is removed; all remaining output must match exactly.
    """
    lines = declared.splitlines(keepends=True)
    if lines and _COMMAND_LINE.match(lines[0].rstrip("\r\n")):
        return "".join(lines[1:])
    return declared


def _honest_segments(text):
    """Drop intermediate states of a deliberate error demonstration.

    Lessons about debugging intentionally break the program and show the
    resulting wrong output/report before restoring it.  Those intermediate
    states are not claims about the correct workspace materials, so numeric and
    terminal-output checks must not compare them with the final workspace.
    """
    kept = []
    suspect = False
    for line in str(text or "").splitlines():
        if re.search(r"故意|改错|写错|漏报|误判|错误示范|反例", line) and re.search(
                r"\*\*|第[一二三四五六七八九十\d]+步|演示|示范|错误", line):
            suspect = True
        elif suspect and re.search(r"改回|恢复|修正.{0,12}(?:后|再)|重新运行|回到正确|正确状态", line):
            suspect = False
        if not suspect:
            kept.append(line)
    return "\n".join(kept)


def workspace_output_errors(row):
    """Check that terminal output shown in the lesson matches workspace stdout.

    This is a source-boundary check.  It catches a lesson that contains
    executable code and an internally consistent workspace but teaches a
    different output ordering in prose.
    """
    workspace = row.get("workspace") if isinstance(row, dict) else None
    if not isinstance(workspace, dict):
        return []
    variants = workspace_variants(row)
    expected_stdouts = {
        item["stdout"].replace("\r\n", "\n").replace("\r", "\n")
        for item in variants
        if isinstance(item.get("stdout"), str)
    }
    errors = []
    demo = _honest_segments(str(row.get("demo", "")))
    for snapshot, section in _claim_sections(demo, variants):
        if snapshot is None or not isinstance(snapshot.get("stdout"), str):
            continue
        blocks = _declared_output_blocks(section)
        if not blocks:
            continue
        declared = blocks[-1]
        expected = snapshot["stdout"].replace("\r\n", "\n").replace("\r", "\n")
        if declared == expected:
            continue
        shown = [_strip_leading_command_line(block) for block in blocks]
        if shown[-1] == expected:
            continue
        # A lesson can walk through several declared inputs (for example
        # "change to one line, then change back") without naming every variant
        # in prose.  If every shown fence is a truthful output of some declared
        # workspace material, the final fence need not belong to the primary
        # snapshot specifically.
        if len(variants) > 1 and all(block in expected_stdouts for block in shown):
            continue
        errors.append(
            f"{row.get('id')} demo终端输出与workspace {snapshot['id']} 不一致："
            f"声明 {declared!r}，实际 {expected!r}"
        )
    return errors


def _claim_subject_file(section, position):
    """Return the file named most recently in the same sentence clause."""
    window = section[max(0, position - 180):position]
    boundary = max(window.rfind(separator) for separator in "。；！？\n")
    clause = window[boundary + 1:] if boundary >= 0 else window
    names = re.findall(r"[A-Za-z][A-Za-z0-9_-]*\.txt", clause)
    return names[-1] if names else None


def workspace_material_errors(row):
    """Check that prose claims match the exact executable input material."""
    workspace = row.get("workspace") if isinstance(row, dict) else None
    if not isinstance(workspace, dict):
        return []
    variants = workspace_variants(row)
    errors = []
    if len(variants) == 1 and re.search(r"无坏行.*(?:全是坏行|全坏行)|(?:全是坏行|全坏行).*无坏行", str(row.get("demo", ""))):
        errors.append(f"{row.get('id')} 示范包含两种输入边界，workspace 必须提供命名 variants 材料")
        return errors
    if len(variants) > 1 and any(item.get("_invalid") for item in variants):
        errors.append(f"{row.get('id')} workspace variants 中存在无效材料")
        return errors
    errors.extend(workspace_output_errors(row))
    demo = _honest_segments(str(row.get("demo", "")))
    for snapshot, section in _claim_sections(demo, variants):
        if snapshot is None or not isinstance(snapshot.get("text"), str):
            continue
        facts = _line_facts(snapshot["text"])
        bad_match = re.search(
            r"坏行(?:是|为|：|:)\s*([0-9][0-9,，、\s]*(?:\s*和\s*[0-9]+)?)",
            section,
        )
        if bad_match:
            claimed = _numbers(bad_match.group(1))
            if claimed != facts["bad"]:
                errors.append(
                    f"{row.get('id')} workspace {snapshot['id']} 的坏行号与 demo 不一致："
                    f"声明 {claimed!r}，实际 {facts['bad']!r}"
                )
        valid_match = re.search(
            r"有效行(?:总数)?\s*(?:为|是|：|:|=)\s*"
            r"(?:\d+\s*-\s*\d+\s*=\s*)?(\d+)",
            section,
        )
        if valid_match and int(valid_match.group(1)) != facts["valid"]:
            errors.append(
                f"{row.get('id')} workspace {snapshot['id']} 的有效行数与 demo 不一致："
                f"声明 {valid_match.group(1)}，实际 {facts['valid']}"
            )
        total_match = re.search(r"(?:文本(?:中)?|输入(?:文件)?|文件)\s*(\d+)\s*行", section)
        if not total_match:
            for candidate in re.finditer(r"(?:共|总共|共有)\s*(\d+)\s*行", section):
                clause_start = max(
                    (section.rfind(sep, 0, candidate.start()) for sep in "。；！？\n"),
                )
                clause = section[clause_start + 1:candidate.start()]
                # “22行中坏行是第3、7、11行，共3行” counts bad lines, not
                # the total; likewise “有效行共17行” counts valid lines.
                if re.search(r"(?:坏行|有效行)[^。；！？\n]*$", clause):
                    continue
                total_match = candidate
                break
        primary_input = str(snapshot.get("input") or "")
        subject_file = _claim_subject_file(section, total_match.start()) if total_match else None
        # A full-delivery rehearsal describes the primary input for one run
        # and a second temporary file (for example other.txt, "共4行") for the
        # very next run.  The second file's line count must not be compared
        # against the primary workspace snapshot.
        about_other_file = bool(
            subject_file and primary_input
            and subject_file.casefold() != primary_input.casefold()
        )
        if total_match and not about_other_file and int(total_match.group(1)) != facts["total"]:
            errors.append(
                f"{row.get('id')} workspace {snapshot['id']} 的总行数与 demo 不一致："
                f"声明 {total_match.group(1)}，实际 {facts['total']}"
            )
    if re.search(r"系统准备的.*(?:全是坏行|全坏行)", str(row.get("demo", ""))) and not any(
        "allbad" in item["id"].casefold() or "全坏行" in item["id"] for item in variants
    ):
        errors.append(f"{row.get('id')} demo 声称系统准备了全坏行材料，但 workspace 未提供对应 variant")
    return errors


def project_errors(row, previous):
    state = project_snapshot([row])
    variants = workspace_variants(row)
    errors = []
    if not isinstance(row.get("workspace"), dict):
        return ["缺少工作区 input、text、stdout、report"]
    if not isinstance(row.get("workspace", {}).get("variants", []), list):
        errors.append("workspace.variants 必须是数组")
    if any(item.get("_invalid") for item in variants):
        errors.append("workspace variants 中存在无效对象")
    errors.extend(workspace_material_errors(row))
    if not {"input", "text", "stdout", "report"} <= state.keys():
        return errors + ["缺少工作区 input、text、stdout、report"]
    name = state["input"]
    if name is not None and (not isinstance(name, str) or not re.fullmatch(
            r"(?!report\.txt$|(?:con|prn|aux|nul|com\d|lpt\d)\.)[a-z][a-z0-9_-]{0,47}\.txt", name, re.I)):
        return errors + ["输入须为工作区内的独立文本文件"]
    if (not isinstance(state["text"], str) or not isinstance(state["stdout"], str)
            or state["report"] is not None and not isinstance(state["report"], str)):
        return errors + ["输入内容、终端输出和报告应为准确的文本"]
    if (name is None) != (len(previous) == 0 and row["id"] == "cap.1") or (not name and state["text"]):
        return errors + ["第一课不读文件，从第二课起必须提供输入文件"]
    if not state["main.py"]:
        return errors + ["示范必须给出完整的 main.py"]
    try:
        tree = ast.parse(state["main.py"])
        compile(tree, "main.py", "exec")
    except (SyntaxError, ValueError) as error:
        return errors + [f"示范代码语法错误 {error}"]
    inputs, outputs = set(), set()
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call) or not isinstance(node.func, ast.Name) or node.func.id != "open":
            continue
        try:
            filename = ast.literal_eval(node.args[0])
            mode_node = next((arg.value for arg in node.keywords if arg.arg == "mode"), None)
            mode = ast.literal_eval(node.args[1]) if len(node.args) > 1 else (
                ast.literal_eval(mode_node) if mode_node else "r")
        except (ValueError, IndexError, TypeError):
            return errors + ["示范中 open 直接写出文件名和模式"]
        if not isinstance(filename, str) or mode not in ("r", "w", "rt", "wt"):
            return errors + ["仅支持读取本课输入或覆盖写入 report.txt"]
        (outputs if "w" in mode else inputs).add(filename)
    if inputs != ({name} if name else set()):
        errors.append(f"示范代码读取 {sorted(inputs)}，与提供的输入 {name} 不一致")
    if outputs != ({"report.txt"} if state["report"] is not None else set()):
        errors.append("报告文件与示范代码写入目标不一致")
    if previous and project_snapshot(previous).get("report") is not None and not outputs:
        errors.append("丢失了此前已完成的报告写入能力")
    return errors


def render_workspace(row, previous):
    """Make invisible input bytes reproducible, even if the editor expands tabs."""
    state = project_snapshot([row])
    name = state["input"]
    if not name:
        return "## 本课工作区\n\n本课从空文件夹开始，只创建 `main.py`。"
    prior = project_snapshot(previous).get("input")
    change = (f"本课从 `{prior}` 切换到 `{name}`，请用下方完整示范替换 `main.py`。"
              if prior and name != prior else f"本课程序读取 `{name}`。")
    # Keep all model data inside single quoted literals. PowerShell also treats
    # curly quotes as delimiters, so emit those characters by code point.
    value = " + ".join(
        f"[char]{ord(part)}" if len(part) == 1 and part in "\r\n\t‘’‚‛“”„‟" else
        "'" + part.replace("'", "''") + "'"
        for part in re.split(r"([\r\n\t‘’‚‛“”„‟])", state["text"])
    )
    rendered = (
        f"## 准备本课数据\n\n{change} 在 `webtool` 文件夹地址栏输入 `powershell` 并回车。"
        f"下面的命令会用课程数据覆盖该目录中的 `{name}`，有个人资料请先备份。"
        "这条备用命令可精确还原输入，已手工建好文件可跳过。[char]10 表示换行，[char]9 表示制表符。"
        "整行复制到 PowerShell 后回车，无输出表示命令已结束。用记事本查看即可，无需重新保存。\n\n"
        f"```powershell\n[IO.File]::WriteAllText((Join-Path $PWD '{name}'), ({value}))\n```\n\n"
        "用 ↓ 表示一次换行，用 ⇥ 表示制表符。输入内容如下。\n\n```text\n"
        + (state["text"].replace("\t", "⇥").replace("\n", "↓\n") or "（空文件）") + "\n```"
    )
    variants = row.get("workspace", {}).get("variants", [])
    if isinstance(variants, list):
        for variant in variants:
            if not isinstance(variant, dict) or not isinstance(variant.get("text"), str):
                continue
            label = variant.get("id") or "备用材料"
            variant_name = variant.get("input") or name
            shown = variant["text"].replace("\t", "⇥").replace("\n", "↓\n") or "（空文件）"
            rendered += (
                f"\n\n### 备用输入材料 `{label}`\n\n"
                f"需要演示该边界时，将下面的内容临时放入 `{variant_name}`，"
                f"再按正文说明将它改名为 `{name}` 后运行。演示完成后恢复文件名。\n\n"
                "```text\n" + shown + "\n```"
            )
    return rendered
