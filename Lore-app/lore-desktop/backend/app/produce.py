"""生产链编排（§5.1 C/D 行 2026-10-03 拍板）：后端承担总控的机械职责。

产课链（单节点）：讲解派工（learning-coach）→ 出题派工（practice-evaluator
时机一；实验课走实验材料派工，不派讲解）→ render_lesson.py 渲染 →
check_lesson.py 质检 → 按路径模式归属打回（上限 MAX_RETRIES 轮，重派附报错
原文证据）→ 耗尽建质检工单（handoff）。派工 envelope 契约失败（模型偶发
畸形 JSON）同样原值重派 MAX_RETRIES 次，耗尽转 error 停止。

打回归属只认路径模式（roles.OWNERSHIP），不实现第二份归属规则。
事件一律经 emit 回吐（stage/retry/handoff/done/error），SSE 路由转发进会话。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable

import yaml

from . import audit, course_research, prompts
from . import curriculum_store as cs
from . import draft as draft_svc
from . import engine_node
from . import roles, tickets as tickets_svc
from .config import engine_doc_path
from .learning_contract import CHECKPOINT_ANCHOR, checkpoint_for, valid_question
from .lesson_paths import (
    lesson_rel as lesson_rel,
    _seq,
    lab_rel as lab_rel,
    lab_solution_rel as lab_solution_rel,
    lab_entry_link as lab_entry_link,
)
from .lesson_delivery import _delivered_digest, _missing_delivery_files, _write_and_promote
from .lesson_quality import LessonReadabilityError, readability_problems, review_lesson
from .quiz_bank import read_quiz_file

PRACTICE_GUIDANCE = (
    "沿用课程实践环境，不随意换 IDE、终端、语言标准或依赖。给出可复现的操作路径、输入与预期结果。"
    "明确预期如何核对，可观察证据用输出、可见状态或作品表示；未经实际执行的结果只写为预期。"
    "针对本课要点安排一项与演示有区别的独立任务，给一条常见失败的诊断线索。"
)

VISUAL_GUIDANCE = (
    "流程图是可选项。只有需要同时看清分支、汇合、回路或难以用文字说明的顺序时才画。"
    "顺着两三条命令就能做完的操作直接写步骤。"
    "确实需要图时用 ~~~course-flow，首行写标题。简单顺序可逐行写 2–8 个步骤；"
    "有分支时每行写 `a | start | 进入任务`、`b | decision | 条件满足？` 或 "
    "`c | end | 完成 | 可选补充说明` 一类的节点，类型限 start、step、decision、end，"
    "再逐行写 `a -> b`、`b -> c | 是` 一类的连线。最多 8 个节点、12 条线。"
    "图标题不超过 60 字，节点标题不超过 48 字，补充说明不超过 64 字，线标签不超过 24 字，用 ~~~ 结束。"
    "版本、参数或数据对比优先用 Markdown 表格，写清条件、单位或来源。"
    "把图表与对应操作放在一起，图注只指出该看哪里。不同形式不重复同一组步骤。"
)

MAX_RETRIES = 2
# 派工路由 → 归属展示名（与 stage 标签一致；重试事件给 UI 显示用）
DISPATCH_OWNERS = {
    "produce_content": "讲解",
    "produce_quiz": "出题",
    "produce_experiment": "出题",
}
# 强制重做口径：工具循环与单次回落共用同一份文案（措辞不绑具体工具/交付形态）。
FORCED_REDO_NOTE = (
    "\n\n【本轮为强制重做】必须重新生成并交付完整产物，"
    "不得以已存在的旧文件代替；旧文件不算本轮交付。"
)
Event = dict[str, Any]
Emit = Callable[[Event], Awaitable[None]]


def required_artifacts(
    route: str, index: int, node_id: str, kind: str = "概念"
) -> tuple[str, ...]:
    """本条派工路由必须交付的目标产物（本节点、本角色自己的文件）。

    只用于「接受既有交付」的保守判定：路径由 index+node_id 唯一确定，天然排除
    其它节点/其它角色的文件；出题路由只认它自己的题库（内容文件由讲解路由负责）。

    `kind` 决定 lab 是否随本路由交付：`实操` 的整套 lab（任务/材料 + 参考解）归
    出题（practice-evaluator 是 lab 唯一 owner，见文件归属表），`实验` 的实操任务
    同样归实验材料派工。缺一份 `check_lesson` 就按 kind 阻断，故必须一并 gate。
    """
    if route == "produce_quiz":
        required = [lesson_rel(index, node_id, "quiz.json")]
        if kind == "实操":
            required.append(lab_rel(index))
            required.append(lab_solution_rel(index))
            required.append("lab/README.md")
        return tuple(required)
    if route == "produce_experiment" and kind == "实验":
        return (lesson_rel(index, node_id, "md"), lab_rel(index), lab_solution_rel(index), "lab/README.md")
    return (lesson_rel(index, node_id, "md"),)


def lesson_availability(base: Path, index: int, node_id: str, kind: str) -> dict:
    routes = ("produce_experiment",) if kind == "实验" else ("produce_content", "produce_quiz")
    required = [path for route in routes for path in required_artifacts(route, index, node_id, kind)]
    missing = []
    for path in required:
        try:
            if (base / path).stat().st_size == 0 or not (base / path).is_file():
                missing.append(path)
            elif path.endswith(".quiz.json"):
                data = json.loads((base / path).read_text(encoding="utf-8"))
                if not isinstance(data, dict) or not any(
                    isinstance(questions, list) and any(
                        isinstance(item, dict) and item.get("q") for item in questions
                    ) for questions in data.values()
                ):
                    missing.append(path)
        except (OSError, ValueError):
            missing.append(path)
    if not missing:
        missing.extend(problem["path"] for problem in checkpoint_problems(base, index, node_id))
    return {"state": "ready" if not missing else "missing" if len(missing) < len(required) else "unprepared",
            "missing": missing}


def existing_lesson_page(base: Path, index: int, node_id: str) -> Path:
    page = base / lesson_rel(index, node_id, "md")
    if page.is_file():
        return page
    matches = [candidate for candidate in page.parent.glob("*.md")
               if candidate.name.partition("-")[0].isdigit() and candidate.name.partition("-")[2] == f"{node_id}.md"]
    return matches[0] if len(matches) == 1 else page


def _read_existing_delivery(base: Path, required: tuple[str, ...]) -> list[dict[str, str]] | None:
    """保守读取 base 下 required 每一份产物（存在、可读、非空），任一不满足返回 None。

    只在「本轮 run_check 通过 + 本轮没有新交付」时用作既有交付，绝不凭文件存在放行：
    调用方还必须确认 check_passed 与 regenerate=False。
    """
    if not required:
        return None
    from .tools import SandboxError, safe_write_target

    files: list[dict[str, str]] = []
    for relative in required:
        try:
            target = safe_write_target(base, relative)
            if not target.is_file():
                return None
            content = target.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError, SandboxError):
            # 读不到 / 不是 UTF-8 ⇒ 不可复用（宁可回落重做，也不把坏文件当交付）。
            return None
        if not content.strip():
            return None
        files.append({"path": relative, "content": content})
    return files


def is_draft(base: Path) -> bool:
    return base.parent.name == draft_svc.DRAFTS_DIR.name


def workspace_of_subject(base: Path) -> Path:
    """<WS>/.learning/subjects/<slug> → <WS>（工单归属用）。

    注意与共享层 `base.parent.parent`（= <WS>/.learning）区分：工件目录是三层父级，别混用。
    """
    return base.parent.parent.parent


def _relativize(path: str, base: Path) -> str:
    try:
        resolved = Path(path).resolve()
        return str(resolved.relative_to(base.resolve())).replace("\\", "/")
    except ValueError:
        return str(path).replace("\\", "/")



def _owner_of_problem(problem: dict[str, str]) -> str:
    """检查器报错的归属：题库/quiz 类问题归出题（learning-system 打回表：
    "题库与锚点对不上的打回「出题评估」"，与报错挂在哪份文件上无关）；
    其余按产物路径映射，.html 前缀的报错再从消息正文里找被引用的产物路径。"""
    message = str(problem.get("message") or "")
    if re.search(r"题库|quiz", message, re.IGNORECASE):
        return "出题"
    if "缺少实操引用" in message:
        return "讲解"
    if re.search(r"lab[/\\]|实操任务|参考答案", message, re.IGNORECASE):
        return "出题"
    path = str(problem.get("path") or "")
    owner = roles.owner_of(path)
    if owner == "总控" and path.endswith(".html"):
        for match in re.finditer(r"(?:lab/[\w./\\-]+|[\w./\\-]+\.(?:md|quiz\.json|yaml))", message):
            candidate = roles.owner_of(match.group(0).replace("\\", "/"))
            if candidate != "总控":
                return candidate
    return owner


def problem_owner_for_node(problem: dict[str, str], kind: str) -> str:
    """节点相关的归属修正：实验课不派讲解，其实验说明页（lessons/*.md）归出题。"""
    owner = str(problem.get("owner") or "总控")
    if kind == "实验" and owner == "讲解":
        return "出题"
    return owner




# ---------- 基目录感知的读写（草稿或工作区科目） ----------


def _read_base_yaml(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        with path.open("r", encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError):
        return {}
    return data if isinstance(data, dict) else {}


def _curriculum_of(base: Path, slug: str) -> list[dict[str, Any]]:
    # 工作区科目一律按 base 直接读盘：不依赖 workspace_ctx 的全局发现，工单重试才能
    # 落在该工单真实归属的工作区（而不是当前请求绑定/默认工作区）。
    if is_draft(base):
        curriculum = draft_svc.draft_curriculum(slug)
    else:
        curriculum = _read_base_yaml(base / "curriculum.yaml")
    return [n for n in ((curriculum or {}).get("nodes") or []) if isinstance(n, dict)]


def _progress_of(base: Path, slug: str) -> dict[str, Any]:
    if is_draft(base):
        return draft_svc.draft_progress(slug)
    data = _read_base_yaml(base / "progress.yaml")
    data.setdefault("nodes", {})
    data.setdefault("misconceptions", [])
    data.setdefault("project", {"current": ""})
    return data


def _glossary_text(base: Path) -> str:
    path = base / "GLOSSARY.md"
    return path.read_text(encoding="utf-8") if path.is_file() else "（术语表未建）"


def _mission_text(base: Path) -> str:
    path = base / "MISSION.md"
    if path.is_file():
        return path.read_text(encoding="utf-8")
    subject = base / "subject.yaml"
    return subject.read_text(encoding="utf-8") if subject.is_file() else "（科目使命未建）"


def _resources_text(base: Path) -> str:
    path = base / "RESOURCES.md"
    return path.read_text(encoding="utf-8") if path.is_file() else "（资源清单未建）"


def _research_text(base: Path, *, include_sources: bool = True) -> str:
    research = course_research.load(base)
    if research is None:
        return ""
    return research.prompt_text(include_sources=include_sources)


def _reference_terms(text: str) -> set[str]:
    terms = set(re.findall(r"[a-z][a-z0-9_]+", text.casefold()))
    for run in re.findall(r"[\u3400-\u9fff]+", text):
        terms.update(run[i:i + 2] for i in range(len(run) - 1))
    return terms


def _source_passages(path: Path, text: str):
    """Yield paragraphs with their source heading and line number."""
    headings: list[tuple[int, str]] = []
    line = 1
    for block in re.split(r"(\n[ \t]*\n+)", text):
        start = line
        line += block.count("\n")
        block = block.strip()
        if not block:
            continue
        lead = re.match(r"^(#{1,6})\s+([^\n]+)", block)
        if lead:
            level = len(lead[1])
            headings = [(depth, label) for depth, label in headings if depth < level]
            headings.append((level, lead[2].strip()))
        heading = " / ".join(label for _, label in headings)
        for offset in range(0, len(block), 1600):
            part = block[offset:offset + 1600]
            yield path.name, start + block.count("\n", 0, offset), heading, part


def _reference_blocks(base: Path, query: str, budget: int = 8000) -> str:
    """Select traceable source passages under one budget for the lesson."""
    terms = _reference_terms(query)
    candidates = []
    for path in sorted((base / "reference").glob("*.md")):
        try:
            passages = list(_source_passages(path, path.read_text(encoding="utf-8")))
        except (OSError, UnicodeError):
            continue
        for name, line, heading, passage in passages:
            rank = len(terms & _reference_terms(passage)) + len(terms & _reference_terms(heading))
            candidates.append((rank, name, line, heading, passage))
    blocks: list[str] = []
    seen: set[str] = set()
    for _, name, line, heading, passage in sorted(candidates, key=lambda entry: -entry[0]):
        normalized = " ".join(passage.casefold().split())
        if normalized in seen:
            continue
        block = f"【来源 {name} · 第 {line} 行{f' · {heading}' if heading else ''}】\n{passage}"
        if len(block) + 2 > budget:
            continue
        blocks.append(block)
        seen.add(normalized)
        budget -= len(block) + 2
    return "\n\n".join(blocks)


def _pool_text(base: Path) -> str:
    pool = base / "assets" / "img" / "pool.md"
    if not pool.is_file():
        return "（图片库为空：没有已采集的图）"
    return pool.read_text(encoding="utf-8")


def _carrier(base: Path) -> str:
    subject = base / "subject.yaml"
    if subject.is_file():
        match = re.search(r"^carrier:\s*(.+)$", subject.read_text(encoding="utf-8"), re.MULTILINE)
        if match:
            return match.group(1).strip()
    return "练习页"


# ---------- 派工值组装（拍板②：路径 → 内容内联） ----------


def _node_block(node: dict[str, Any]) -> list[str]:
    return [
        f"【节点 id】{node['id']}",
        f"【节点标题（front matter 的 title 必须逐字用它）】{node.get('title', '')}",
        f"【课型 kind】{node.get('kind', '概念')}",
        f"【学习目标 objective】{node.get('objective', '')}",
        f"【场景钩子 problem】{node.get('problem', '')}",
        f"【侧重 practice】{node.get('practice', '')}",
        f"【易错点 pitfalls】{'；'.join(node.get('pitfalls') or []) or '无'}",
    ]


def _prerequisite_summary(base: Path, slug: str, node: dict[str, Any]) -> str:
    route = {entry.get("id"): (index, entry) for index, entry in enumerate(_curriculum_of(base, slug), 1)}
    lines = []
    budget = 3600
    for pre in node.get("prerequisites") or []:
        index, target = route.get(pre, (0, {}))
        lines.append(f"- {target.get('title', pre)}（{pre}）：{target.get('objective', '')}")
        if not index or budget <= 0:
            continue
        path = base / lesson_rel(index, pre, "md")
        try:
            with path.open(encoding="utf-8") as stream:
                excerpt = stream.read(min(1200, budget)).strip()
        except (OSError, UnicodeError):
            continue
        if excerpt:
            lines.append(f"  已交付课件开篇节选（{path.name}）：\n{excerpt}")
            budget -= len(excerpt)
    return "\n".join(lines) or "（无前置节点）"


def _lab_delivery_values(base: Path, index: int) -> str:
    overview = base / "lab" / "README.md"
    previous = overview.read_text(encoding="utf-8") if overview.is_file() else "（尚未建立）"
    return "\n".join([
        "【实操材料交付（本轮必需，不得只交题库）】",
        f"载体：{_carrier(base)}；沿用该载体，不要求学生换工具。",
        f"任务入口：{lab_rel(index)}；参考解：{lab_solution_rel(index)}。",
        "必须交付 lab/README.md 整份，保留原有任务表并加入本课任务与卡壳顺序。",
        "任务入口聚焦一个独立任务，含启动步骤、留白任务、自查步骤与验收样例。提供一组正常输入和一组真正覆盖边界的输入；配套文件按载体实际需要交付。",
        "参考解与任务分开放；不要伪造测试执行结果或把完整答案放入学生留白任务。",
        "以下为原 lab/README.md（只增补本课，不删除已有任务）：",
        previous,
    ])


# `::: code` 规范摘录拿不到时（engine-node 未 setup、上游改了标题）的手写回落：
# 边界与报错码与规范 §4 同口径，派工不因缺文件中断。
_CODE_SPEC_FALLBACK = """\
`::: code <语言>` + 可选 `alt:` / `caption:`（框内解释槽；要框内解释才用它，普通围栏照旧）
- 指令参数只当一个语言标签用、可省（`::: code term`）；认的标签与围栏同一张表，写别的报 code-lang
- `alt:` / `caption:` 写在块里的单独两行、必须在原文开始之前；写到指令头也报 code-lang
- 两个字段都可选；写了没值报 code-field；字段之后一行原文都没有报 code-body
- 原文逐字保留（缩进、空行、行首 # / ::: 都不动），收尾是单独的 ::: 行
- 边界：原文首行自己长得像 alt: / caption: 会被当字段吃掉——整块就是这种形状时改用普通围栏
- 呈现：caption 渲染在代码框内、代码下方，不编号；alt 落 role="group" aria-label（读屏报组名）"""


def _code_directive_spec() -> str:
    """`::: code` 规范摘录：读**引擎包内**《课件内容格式》§4 那一节，内联进产课派工值。

    为什么内联：派工沙箱 read_roots 只有科目目录（见本文件 dispatch 的 ToolContext），
    模型自己读不到仓库根的规范文档，SKILL.md 里「`::: code` 的写法见规范 §4」的指针是
    悬空的——照 build.py 内联包内 schema 的先例，把规则送到模型手里，少赔门禁自修轮。
    读包内那份：与门禁 sm-validate lesson 实际执行的 format.ts 同版本；仓库根那份是
    同步副本，不作判定源（AGENTS.md 规矩 3）。
    摘不到（engine-node 未 setup、上游改了标题）时回落手写摘要，派工不因缺文件中断。
    """
    path = engine_doc_path("docs/规范/课件内容格式.md")
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return _CODE_SPEC_FALLBACK
    start = next(
        (i for i, line in enumerate(lines) if line.startswith("### ") and "::: code" in line), None
    )
    if start is None:
        return _CODE_SPEC_FALLBACK
    end = next(
        (i for i in range(start + 1, len(lines)) if lines[i].startswith(("## ", "### "))), len(lines)
    )
    return "\n".join(lines[start:end]).strip()


def _checkpoint_values(node: dict, *, writing_quiz: bool) -> str:
    if not checkpoint_for(node):
        return ""
    if writing_quiz:
        return (
            f"【独立验收】题库键 `{CHECKPOINT_ANCHOR}` 下恰好一道开放题。"
            "用新的输入、案例或限制落实本课独立任务，提供完整前提，要求提交产出和判断依据。"
            "题面只给任务和交付要求；answer 给一个可对照的参考成果，criteria 至少两条可单独判断的达标证据，每条单独一行。"
            "实操题要求记录结果或测试输出、说明关键选择；结课挑战整合前置技能，不引入未教过的工具。"
        )
    return (
        "【独立验收】用一个完整例子示范，再安排新情境中的独立任务。"
        "给出可逐步撤掉的提示和常见错误定位；正文不提前展示独立题的解法。"
        f"在末尾留且只留一处 `::: quiz L3 锚点：{CHECKPOINT_ANCHOR}`，以单独一行 `:::` 结束。"
    )


def content_values(base: Path, slug: str, node: dict[str, Any], index: int) -> str:
    """讲解派工值：节点字段逐字 + 前置摘要 + 使命/术语/资源清单 + reference/ 原文 + 图片索引。"""
    research = course_research.load(base) if index == 1 else None
    return "\n".join(
        [
            "【本课任务】把下面的节点讲成一节课，产出「课件内容文件」。",
            "Markdown 首部必须使用 YAML front matter，至少包含 title 与 goal。title 使用节点标题，goal 使用节点 objective。",
            "第一个屏幕就给读者可执行的第一步或可观察的现象。开场最多两句，不另设目标、背景或导读小节。"
            "围绕一个完整可复现的例子展开：必要前提、实际操作、预期结果。每一步只解释影响结果的关键条件。",
            ("【Python 安装首课】按打开终端检查、选择下载渠道、完成安装、验证版本、保存并运行第一个脚本的顺序写。"
             "每步给操作位置、命令适用环境和预期现象。含安装后的版本命令、完整的 print 示例及预期输出。"
             "遇到找不到命令时，给出可执行的排查步骤。"
             if research and research.python_setup else ""),
            ("【Windows 安装核对】按选用的 Python 版本写一条安装主线。旧环境仅给确有需要的短提示和官方入口。"
             "官方依据：https://docs.python.org/3/using/windows.html"
             if research and research.python_setup and research.device and research.device.system == "Windows" else ""),
            ("【有基础首课】先写一个名为「起点自测」的二级小节。用一项短任务检查本课所需基础，给出可核对的通过标准；"
             "通过就进入应用案例，卡住时提供针对该缺口的简短回顾。"
             if research and research.entry_diagnostic else ""),
            "用 2–4 个按任务命名的短小节作为常见篇幅。不要用「本课成果」「关键步骤」「最短步骤」重复展开同一流程。"
            "交稿前逐段删去可以省掉的文字：检查删了以后读者是否仍能完成目标、理解结果或诊断最可能的失败。"
            "操作主线只用课程约定的平台和工具。替代平台、内部原理和少见异常只在目标明确需要时展开；必要排错紧挨出错步骤，一条现象配一个动作。",
            PRACTICE_GUIDANCE,
            VISUAL_GUIDANCE,
            "常规短课优先留一个锚点，让读者先脱离例子预测或完成短变式，作答后再看反馈。"
            "实操页承担完整任务与参考解，正文只做简短引入与跳转，避免重复题面。",
            "交付汇报按锚点简述：要验证的学习目标、学生已读到的前提、允许用于对照的事实或结果。资料引文只作教学依据。",
            *_node_block(node),
            _checkpoint_values(node, writing_quiz=False),
            f"【课件内容文件相对路径（files[0].path 用它）】{lesson_rel(index, str(node['id']), 'md')}",
            (
                f"【实操入口】正文必须含 [开始实操]({lab_entry_link(index)})。"
                "你只负责入口及讲解；实操任务与参考解由出题角色随后交付，不因暂缺材料删除入口。"
                if node.get("kind") == "实操" else ""
            ),
            "",
            "【`::: code` 怎么写（规范 §4 摘录；要框内解释才用它，普通围栏照旧）】",
            _code_directive_spec(),
            "",
            "【前置节点摘要（总控生成）】",
            _prerequisite_summary(base, slug, node),
            "",
            "【科目使命】",
            _mission_text(base),
            "",
            "【术语表（用词以此为准）】",
            _glossary_text(base),
            "",
            "【资源清单】",
            _resources_text(base),
            _research_text(base),
            "仅把本课实际采用的联网摘要写入 `::: resources`，保留对应搜索 URL，说明可核对什么。"
            "摘要无法核实的时效性结论给出学员核查方法。教材或本地资料按实际存在的路径引用。",
            "",
            "【reference/ 落盘原文（讲解以此为准，没给就不虚构）】",
            _reference_blocks(base, "\n".join(_node_block(node)[1:])) or "（reference/ 暂无落盘资料）",
            "",
            "【图片库索引】",
            _pool_text(base),
            "（课件配图优先从索引挑；没有合适的图就不放图，不要虚构索引行。）",
        ]
    )


def quiz_values(base: Path, slug: str, node: dict[str, Any], index: int, content: str) -> str:
    """出题派工值（时机一）：节点 kind + 课件内容文件全文（锚点从中读，键逐字对应）。"""
    return "\n".join(
        [
            "【本课任务】为下面这节课出题（时机一 · 出题）。",
            '题库文件 content 是一个 JSON 对象的文本，例如 {"课件中的锚点": [{"q": "题干", "opts": ["选项A", "选项B", "选项C"], "ans": 1, "why": "判断依据"}]}。'
            "键逐字使用课件锚点，普通锚点默认各一道题，并让正确选项分布在不同位置。",
            "题目只使用本课或前置课教过的概念，改变示例的输入或条件。单选题答案从 0 开始，干扰项对应具体误解，解析解释证据。",
            "开放题的 criteria 每行写一条可观察的证据。预测验证题给出观测材料和步骤，预测和比对字段只写预期及检查方法。",
            "一次交齐所列文件，题干、解析和实操说明写到能独立作答及核对即可。",
            *_node_block(node),
            _checkpoint_values(node, writing_quiz=True),
            f"【实验载体】{_carrier(base)}",
            PRACTICE_GUIDANCE,
            "实操说明与课件的工具设置、运行方式和验收口径保持一致；有代码时提供可独立复跑的输入和边界用例。",
            _research_text(base, include_sources=False),
            f"【题目文件相对路径（files[0].path 用它）】{lesson_rel(index, str(node['id']), 'quiz.json')}",
            _lab_delivery_values(base, index) if node.get("kind") == "实操" else "",
            "",
            "【课件内容文件全文（锚点从中读，题库键逐字对应；内容一个字不改）】",
            content,
        ]
    )


def _compact_delivery(route: str, values: str) -> str:
    """Reduce the secondary request while retaining artifact paths and quiz context."""
    if route == "produce_content":
        instructions, _, references = values.partition("\n【reference/ 落盘原文")
        reference_excerpt = references.partition("\n【图片库索引】")[0].partition("】\n")[2].strip()
        if reference_excerpt:
            instructions += "\n【参考资料摘录】\n" + reference_excerpt[:1800]
        return instructions + "\n【简化交付】交齐必需文件。开场两句，正文保留一个可复现例子与必要排错步骤。"
    if route != "produce_quiz":
        return values + "\n【简化交付】只返必需文件、必要示例和说明；report 保持简短。"
    header, marker, lesson = values.partition("【课件内容文件全文")
    if not marker:
        return values + "\n【简化交付】每个锚点一道题，只交必需文件。"
    lesson = lesson.partition("】\n")[2]
    lesson, delivery_marker, delivery = lesson.partition("\n【交付前自检】")
    lesson = re.sub(r"^::: (?:svg|flow)\b[^\n]*\n[\s\S]*?^:::[ \t]*$", "", lesson, flags=re.M)
    spans = re.split(r"(?=^##\s)", lesson, flags=re.M)
    excerpts = []
    for span in spans:
        anchors = list(re.finditer(r"^::: quiz\b[^\n]*", span, re.M))
        if not anchors:
            excerpts.append(span[:240])
            continue
        excerpts.extend(span[max(0, anchor.start() - 460):anchor.end()] for anchor in anchors)
    return (header.rstrip() + "\n【精简课文】各锚点一题，其余交付要求不变。只用以下已教过的要点出题。\n"
            + "\n\n".join(excerpts) + delivery_marker + delivery)


def experiment_values(base: Path, slug: str, node: dict[str, Any], index: int) -> str:
    """实验材料派工值（时机一 · 实验任务）：说明页 + 实操任务一次出齐。"""
    progress = _progress_of(base, slug)
    return "\n".join(
        [
            "【本课任务】为实验节点一次出齐材料（时机一 · 实验任务）：实验说明页与实操任务。",
            *_node_block(node),
            f"【实验说明页相对路径（files[0].path 用它）】{lesson_rel(index, str(node['id']), 'md')}",
            f"【实操入口】说明页必须含 [开始实操]({lab_entry_link(index)})。",
            _lab_delivery_values(base, index),
            "",
            "【`::: code` 怎么写（规范 §4 摘录；要框内解释才用它，普通围栏照旧）】",
            _code_directive_spec(),
            f"【被验收节点】{'、'.join(node.get('prerequisites') or []) or '无'}",
            f"【项目目标】{(progress.get('project') or {}).get('current') or '以科目使命为准'}",
            "",
            "【科目使命】",
            _mission_text(base),
            "",
            "【术语表（用词以此为准）】",
            _glossary_text(base),
            PRACTICE_GUIDANCE,
            VISUAL_GUIDANCE,
            _research_text(base),
        ]
    )


# ---------- fixture 工厂（E2E）：从派工值提取节点信息，产可过渲染+检查的 envelope ----------


def _fixture_field(values: str, label: str, default: str = "") -> str:
    match = re.search(rf"【{label}[^】]*】([^\n]*)", values)
    return match.group(1).strip() if match else default


def _fixture_path(values: str, default: str) -> str:
    match = re.search(r"【[^】*]*files\[0\]\.path 用它[^】]*】([^\n]*)", values)
    return match.group(1).strip() if match else default


def fixture_content_envelope(values: str) -> dict[str, Any]:
    title = _fixture_field(values, "节点标题", "未命名节点")
    goal = _fixture_field(values, "学习目标", "") or "完成本课学习目标"
    kind = _fixture_field(values, "课型", "概念")
    path = _fixture_path(values, "lessons/0001-x.md")
    match = re.match(r"lessons/(\d+)-", path)
    seq = match.group(1) if match else "0001"
    lab_link = (
        (f"\n实操任务见 [lab/{seq}-stage/README.md](../lab/{seq}-stage/README.md)。\n" if kind == "实操" else "")
    )
    flow = (
        "~~~course-flow\n一次浏览器请求的流程\n"
        "request | start | 浏览器加载页面\n"
        "cache | decision | 有可用缓存？\n"
        "fetch | step | 向服务器发起请求\n"
        "status | decision | 收到响应？ | 超时后允许重试\n"
        "response | end | 浏览器收到响应\n"
        "request -> cache\ncache -> response | 有\ncache -> fetch | 无\n"
        "fetch -> status\nstatus -> response | 是\nstatus -> fetch | 超时重试\n~~~\n\n"
        if seq == "0001" and "【Python 安装首课】" not in values else ""
    )
    content = (
        f"---\ntitle: {title}\ngoal: {goal}\n---\n\n"
        "## 这节课讲什么\n\n"
        f"{goal}。先从一个具体现象入手，把要解决的问题立起来。\n\n"
        f"{flow}"
        f"::: quiz L1 锚点：{title}的核心判断\n\n:::\n\n"
        "::: practice 练习 | 动手试一试\n\n"
        "按本课要点完成一个小练习，把结果记录下来。\n\n:::\n\n"
        "## 小结\n\n"
        f"- 本课围绕「{title}」建立了基本框架\n- 下一课在此基础上继续\n"
        f"{lab_link}"
    )
    if "【Python 安装首课】" in values:
        content = content.replace(
            "## 这节课讲什么\n\n",
            "## 安装并运行 Python\n\n"
            "在官方网站下载适用于当前电脑的安装程序并完成安装。打开新的终端执行 `python --version`。"
            "看到 Python 的版本号后，把 `print(\"学习开始\")` 保存为 hello.py，运行 `python hello.py`，核对输出。"
            "如果命令找不到，重新打开终端并检查安装位置。\n\n"
            "## 这节课讲什么\n\n",
        )
    if "【有基础首课】" in values:
        content = content.replace(
            "## 这节课讲什么\n\n",
            "## 起点自测\n\n打开网络面板，刷新页面并找出一条请求。能指出它的状态即可开始案例。"
            "如果列表为空，先打开网络面板，再刷新页面。\n\n## 这节课讲什么\n\n",
        )
    if "【独立验收】" in values:
        content += f"\n## 独立验收\n\n::: quiz L3 锚点：{CHECKPOINT_ANCHOR}\n:::\n"
    return {
        "files": [{"path": path, "content": content}],
        "report": {"summary": ["fixture 课件内容"]},
    }


def fixture_quiz_envelope(values: str) -> dict[str, Any]:
    path = _fixture_path(values, "lessons/0001-x.quiz.json")
    anchor = re.search(r"::: quiz [^\n]*锚点：([^\n]*)", values)
    key = anchor.group(1).strip() if anchor else "本课核心判断"
    kind = _fixture_field(values, "课型", "概念")
    quiz = {
        key: [
            {
                "q": "同样的内容为什么效果差别很大？",
                "opts": ["是否逐步对照要点验证", "是否凭印象作答", "是否跳过练习"],
                "ans": 0,
                "why": "本课强调动手验证，逐条对照才算掌握。",
            }
        ]
    }
    if "【独立验收】" in values:
        quiz[CHECKPOINT_ANCHOR] = [{
            "kind": "开放题",
            "q": "一次新请求在发送后没得到回复。指出两个可能出现问题的环节，并说明先验证哪一个。",
            "answer": "分别核查请求是否发出、服务端是否收到。先看客户端记录，它能区分本地未发出和发出后无响应。",
            "criteria": "指出两个可以区分的环节\n说明排查顺序与可观察的证据",
        }]
    files: list[dict[str, str]] = [{"path": path, "content": json.dumps(quiz, ensure_ascii=False)}]
    if kind == "实操":
        # 实操课连带 lab 任务与 solutions/（参考答案与任务分开放，check_lesson 会查）
        match = re.match(r"lessons/(\d+)-", path)
        seq = match.group(1) if match else "0001"
        files.append(
            {
                "path": f"lab/{seq}-stage/README.md",
                "content": "# 实操任务\n\n## 任务\n\n按课件里的练习完成一个小任务。\n\n## 自查清单\n\n- 结果可复现\n",
            }
        )
        files.append(
            {
                "path": f"lab/solutions/{seq}-stage/README.md",
                "content": "# 参考解\n\n按任务清单逐步实现即可；运行结果与自查项一致。\n",
            }
        )
        files.append({"path": "lab/README.md", "content": f"# 实操任务\n\n- [本课任务]({seq}-stage/README.md)\n\n卡壳时先检查环境，再按任务自查。\n"})
    return {"files": files, "report": {"summary": ["fixture 题库"]}}


def fixture_experiment_envelope(values: str) -> dict[str, Any]:
    title = _fixture_field(values, "节点标题", "阶段实验")
    goal = _fixture_field(values, "学习目标", "") or "完成阶段验收"
    page_path = _fixture_path(values, "lessons/0001-x.md")
    # lab 目录序号跟课件序号一致（lessons/0003-… → lab/0003-…）
    match = re.match(r"lessons/(\d+)-", page_path)
    seq = match.group(1) if match else "0001"
    content = (
        f"---\ntitle: {title}\ngoal: {goal}\n---\n\n"
        "## 这次要做出什么\n\n"
        f"{goal}。按自查清单逐条对照。\n\n"
        "## 怎么算过\n\n- 每条自查项都能在产物里指出来\n\n"
        f"实操任务见 [lab/{seq}-stage/README.md](../lab/{seq}-stage/README.md)。\n"
    )
    task = "# 阶段实验任务\n\n## 任务\n\n完成阶段产物并逐条自查。\n\n## 自查清单\n\n- 产物能运行\n"
    return {
        "files": [
            {"path": page_path, "content": content},
            {"path": f"lab/{seq}-stage/README.md", "content": task},
            {"path": f"lab/solutions/{seq}-stage/README.md", "content": "# 参考解\n\n逐项核对阶段目标与验收证据。\n"},
            {"path": "lab/README.md", "content": f"# 实验任务\n\n- [本课任务]({seq}-stage/README.md)\n\n卡壳时按任务自查清单排查。\n"},
        ],
        "report": {"summary": ["fixture 实验材料"]},
    }


def fixture_curriculum_envelope(_: str) -> dict[str, Any]:
    from .llm import FIXTURE_CURRICULUM

    return {"files": [], "data": FIXTURE_CURRICULUM, "report": {"summary": ["fixture 大纲"]}}


# ---------- 派工（fixture 模式走工厂；真调用走 roles.dispatch_role） ----------


async def _role_tool_loop(
    provider: dict[str, Any],
    route: str,
    values: str,
    emit: Emit,
    *,
    base: Path,
    node_id: str,
    index: int,
    stage_dir: Path,
    required: tuple[str, ...] = (),
    regenerate: bool = False,
) -> dict[str, Any] | None:
    """K3：角色用写工具交付产物，并用 run_check 在循环内自查自修。

    返回 envelope 等价体（files 来自写工具）；没有任何交付（循环耗尽/降级）返回
    None，由调用方回落既有单次派工链（保留兜底）。

    接受既有交付（2026-10-05 修真实事故）：角色发现规范要求的产物已存在、本轮用
    run_check 复核通过、且未重写（零新文件）时，保守接受这份已核验的**本节点**
    交付（`_read_existing_delivery` 逐份校验存在且非空），不再误判「未交付」而回落。
    regenerate=True（强制重做）时禁用该接受，必须 write_deliver_file 重写新交付。
    """
    from . import agent as agent_svc
    from . import prompts
    from . import tools as tools_svc

    system_text, missing = prompts.inject_role(route, tools_enabled=True)
    if missing:
        await emit({"event": "error", "message": f"角色技能规范缺失：{'、'.join(missing)}"})
        return None
    owner = DISPATCH_OWNERS.get(route, "总控")
    role_id = f"{route}:{uuid.uuid4().hex[:8]}"
    ctx = tools_svc.ToolContext(
        read_roots=[base],
        write_roots=[],
        label="科目目录",
        state={
            "stage_dir": str(stage_dir),
            "base": str(base),
            "node_id": node_id,
            "index": index,
            "files": [],
        },
    )
    user_values = values
    if regenerate:
        user_values += FORCED_REDO_NOTE
    messages = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": user_values},
    ]
    audit.record("dispatch", route=route, loop="tools", values=values)
    await emit({"event": "role_start", "role_id": role_id, "role": owner, "route": route})

    async def on_progress(snapshot: dict[str, Any]) -> None:
        """进度快照 → SSE progress：编排面板显示「第 N 轮 · 已等待 Ns」。"""
        await emit({"event": "progress", "stage": owner, "role_id": role_id, **snapshot})

    async def on_event(event: dict[str, Any]) -> None:
        """角色内事件按角色回放：文本/思维链/工具活动带上 role_id 进入父任务快照。

        工具循环里 run_check 是**角色自检**（拿报错自修），与总控收尾的真渲染/检查
        区分：这里标「交付自检」，最终 render_and_check 仍是「渲染」「检查」。
        """
        etype = str(event.get("type") or "")
        name = str(event.get("name") or "")
        if etype == "tool_call":
            await emit(
                {
                    "event": "role_event",
                    "role_id": role_id,
                    "role": owner,
                    "type": "tool_call",
                    "name": name,
                    "id": str(event.get("id") or ""),
                    "arguments": str(event.get("arguments") or ""),
                }
            )
            if name == "run_check":
                await emit({"event": "stage", "stage": "交付自检", "status": "start"})
        elif etype == "tool_result":
            is_error = bool(event.get("is_error"))
            await emit(
                {
                    "event": "role_event",
                    "role_id": role_id,
                    "role": owner,
                    "type": "tool_result",
                    "name": name,
                    "id": str(event.get("id") or ""),
                    "content": str(event.get("content") or ""),
                    "is_error": is_error,
                }
            )
            if name == "run_check":
                await emit(
                    {
                        "event": "stage",
                        "stage": "交付自检",
                        "status": "fail" if is_error else "done",
                    }
                )
        elif etype in ("text", "reasoning"):
            await emit(
                {
                    "event": "role_event",
                    "role_id": role_id,
                    "role": owner,
                    "type": etype,
                    "content": str(event.get("content") or ""),
                }
            )

    outcome = await agent_svc.run_agent(
        agent_svc.real_turn_source(provider),
        messages,
        ctx,
        on_event,
        tools_svc.schemas(tools_svc.PRODUCE_TOOLS),
        audit_meta={"kind": "produce", "route": route, "node_id": node_id},
        max_seconds=agent_svc.ORCH_MAX_SECONDS,
        on_progress=on_progress,
    )
    files = ctx.state.get("files") or []
    if not files and required and not regenerate and ctx.state.get("check_passed"):
        # 保守接受：本轮 run_check 真通过 + 目标产物（本节点/本角色）已在盘且非空。
        existing = _read_existing_delivery(base, required)
        if existing is not None:
            audit.record(
                "produce_loop_existing_accepted",
                route=route,
                node_id=node_id,
                paths=[item["path"] for item in existing],
            )
            await emit(
                {
                    "event": "role_end",
                    "role_id": role_id,
                    "role": owner,
                    "status": "done",
                    "message": "已有产物经本轮检查通过，未重写",
                }
            )
            return {
                "files": existing,
                "report": {"summary": ["已有产物经本轮检查通过，未重写"]},
            }
    missing_delivery = _missing_delivery_files(files, required)
    if not files or missing_delivery:
        audit.record("produce_loop_incomplete_delivery", route=route, degraded=outcome.degraded, missing=missing_delivery)
        # 回落到单次派工：无增量可回放，只明确角色终态，不假造过程。
        await emit(
            {
                "event": "role_end",
                "role_id": role_id,
                "role": owner,
                "status": "error",
                "message": ("交付缺少：" + "、".join(missing_delivery)) if missing_delivery else "角色工具循环未交付，回落单次派工",
            }
        )
        return None
    await emit({"event": "role_end", "role_id": role_id, "role": owner, "status": "done"})
    return {"files": files, "report": {"summary": [f"{owner} 工具循环交付"]}}


async def dispatch(
    provider: dict[str, Any],
    route: str,
    values: str,
    factory: Callable[[str], dict[str, Any]],
    emit: Emit,
    *,
    base: Path | None = None,
    node_id: str | None = None,
    index: int = 0,
    stage_dir: Path | None = None,
    regenerate: bool = False,
    kind: str = "概念",
    use_role_tools: bool = True,
) -> dict[str, Any] | None:
    """返回 envelope；失败已 emit error 并返回 None。"""
    from .llm import EmptyModelResponse, LLMDeadlineExceeded, is_fixture_mode, supports_tools

    owner = DISPATCH_OWNERS.get(route, "总控")
    if is_fixture_mode():
        role_id = f"{route}:{uuid.uuid4().hex[:8]}"
        await emit({"event": "role_start", "role_id": role_id, "role": owner, "route": route})
        envelope = factory(values)
        await emit({"event": "role_end", "role_id": role_id, "role": owner, "status": "done"})
        return envelope
    values += (
        "\n【交付前自检】在交回文件前自行检查讲解中的事实、示例与学习目标是否一致，"
        "题目与讲解锚点是否对应、参考答案和证据是否能由题面推出。发现问题先修正再交付。"
        "未实际执行的例子只描述预期结果。"
    )
    # 工具调用默认对所有配置的模型开启（2026-10-04）：真实模型优先走角色工具循环，
    # 循环无交付（耗尽/降级）时回落下面的单次派工链兜底。
    loop_fallback = False
    required = required_artifacts(route, index, node_id, kind) if index and node_id else ()
    if use_role_tools and supports_tools(provider) and base is not None and node_id and stage_dir is not None:
        loop_env = await _role_tool_loop(
            provider,
            route,
            values,
            emit,
            base=base,
            node_id=str(node_id),
            index=index,
            stage_dir=stage_dir,
            required=required,
            regenerate=regenerate,
        )
        if loop_env is not None:
            return loop_env
        loop_fallback = True
    if required and (loop_fallback or not use_role_tools):
        values += "\n【完整交付清单】请一次交齐以下非空文件：" + "、".join(required)
    if regenerate:
        # 强制重做口径同样带进单次回落派工值，避免回落路径以旧文件充当交付。
        values = values + FORCED_REDO_NOTE
    from .agent import ORCH_MAX_SECONDS

    last_error: Exception | None = None
    correction = ""
    missing_delivery: list[str] = []
    attempts = MAX_RETRIES + 1 if use_role_tools else 2
    for attempt in range(attempts):
        missing_delivery = []
        role_id = f"{route}:{uuid.uuid4().hex[:8]}"
        start_event: dict[str, Any] = {
            "event": "role_start",
            "role_id": role_id,
            "role": owner,
            "route": route,
            "round": attempt,
            "execution_mode": "fallback" if loop_fallback else "single_call",
        }
        if loop_fallback:
            # 工具循环零交付后的备用单次派工：给 UI 可观测的模式/原因/墙钟。
            start_event["fallback_reason"] = "角色工具循环未交付"
            start_event["max_seconds"] = ORCH_MAX_SECONDS
        await emit(start_event)
        if loop_fallback:
            await emit({"event": "stage", "stage": "备用派工", "status": "start"})
        try:
            limits = {"course_budget": True} if not use_role_tools else {}
            envelope = await roles.dispatch_role(provider, route, values + correction, fixture_kind=route, **limits)
            if required:
                files = roles.envelope_files(envelope)
                missing_delivery = _missing_delivery_files(files, required)
                if missing_delivery:
                    raise ValueError("缺少必需的非空文件：" + "、".join(missing_delivery))
                if route == "produce_content" and not use_role_tools:
                    page = next(file["content"] for file in files if file["path"] == required[0])
                    problems = readability_problems(page)
                    if problems:
                        raise LessonReadabilityError("；".join(problems))
            await emit({"event": "role_end", "role_id": role_id, "role": owner, "status": "done"})
            if loop_fallback:
                await emit({"event": "stage", "stage": "备用派工", "status": "done"})
            return envelope
        except LLMDeadlineExceeded as exc:
            # 单次派工是确定性超时：重试不会成功，直接以准确的超时终态收尾。
            await emit(
                {
                    "event": "role_end",
                    "role_id": role_id,
                    "role": owner,
                    "status": "timeout",
                    "message": f"{owner}备用派工超时：{exc}",
                }
            )
            if loop_fallback:
                await emit(
                    {"event": "stage", "stage": "备用派工", "status": "fail", "message": "备用派工超时"}
                )
            # 机器可读的失败类型：编排方按 code/type 判定终态 timeout，不做字符串匹配。
            await emit(
                {
                    "event": "error",
                    "message": f"{owner}备用派工超时：{exc}",
                    "code": "role_timeout",
                    "type": "timeout",
                }
            )
            return None
        except EmptyModelResponse as exc:
            last_error = exc
            await emit({"event": "role_end", "role_id": role_id, "role": owner, "status": "empty"})
            if attempt + 1 == attempts:
                await emit({"event": "error", "code": "role_empty", "message": f"{owner}未收到可用正文。"})
                return None
            values = _compact_delivery(route, values)
            await emit({"event": "retry", "code": "compact_delivery", "round": attempt + 1, "owners": [owner]})
        except ValueError as exc:
            # 契约失败（模型偶发畸形 JSON）同样按"规格是权威"原值重派：
            # 偶发畸形重滚一次多半就好（实测复派即合规），耗尽再转人工。
            last_error = exc
            correction = "\n【上轮交付问题】" + str(exc)[:600] + "。按文件路径完整重交本角色的产物。"
            await emit(
                {
                    "event": "role_end",
                    "role_id": role_id,
                    "role": owner,
                    "status": "error",
                    "message": str(exc),
                }
            )
            if attempt + 1 == attempts:
                break
            await emit(
                {
                    "event": "retry",
                    "round": attempt + 1,
                    "owners": [owner],
                    "reason": f"{owner}交付不合规，原值重派",
                    "problems": [
                        {
                            "path": f"（{route} 派工）",
                            "line": "",
                            "message": str(exc),
                            "owner": owner,
                        }
                    ],
                }
            )
    if loop_fallback:
        await emit(
            {
                "event": "stage",
                "stage": "备用派工",
                "status": "fail",
                "message": "备用派工多次交付不合规",
            }
        )
    await emit(
        {
            "event": "error",
            "message": f"{owner}连续 {attempts} 次交付不合规，已停止：{last_error}",
            **({"code": "incomplete_role_delivery", "missing": missing_delivery} if missing_delivery else {}),
            **({"code": "lesson_readability"} if isinstance(last_error, LessonReadabilityError) else {}),
        }
    )
    return None


# ---------- 渲染 + 检查 ----------



def checkpoint_problems(base: Path, index: int, node_id: str) -> list[dict[str, str]]:
    node = next((item for item in _curriculum_of(base, base.name) if item.get("id") == node_id), {})
    if not checkpoint_for(node):
        return []
    page = lesson_rel(index, node_id, "md")
    quiz = lesson_rel(index, node_id, "quiz.json")
    try:
        content = (base / page).read_text(encoding="utf-8")
    except (OSError, UnicodeError):
        content = ""
    marker = rf"^::: quiz [^\n]*锚点[：:]\s*{CHECKPOINT_ANCHOR}[ \t]*$"
    if len(re.findall(marker, content, re.MULTILINE)) != 1:
        return [{"path": page, "line": "", "message": "讲解须有一处名为「独立验收」的题目锚点。", "owner": "讲解"}]
    try:
        data = read_quiz_file(base / quiz)
    except (OSError, ValueError):
        data = {}
    questions = data.get(CHECKPOINT_ANCHOR) if isinstance(data, dict) else None
    if not isinstance(questions, list) or len(questions) != 1 or not valid_question(questions[0]):
        return [{"path": quiz, "line": "", "message": "「独立验收」须有一道开放题、参考答案及至少两条逐行填写的达标证据。", "owner": "出题"}]
    return []


def describe_lesson_artifacts(base: Path, index: int, node_id: str) -> dict[str, int]:
    source = existing_lesson_page(base, index, node_id)
    text = source.read_text(encoding="utf-8")
    quiz = source.with_suffix(".quiz.json")
    bank = read_quiz_file(quiz) if quiz.is_file() else {}
    questions = [item for group in bank.values() if isinstance(group, list)
                 for item in group if isinstance(item, dict)]
    return {
        "markdown_bytes": source.stat().st_size,
        "headings": len(re.findall(r"^##\s+", text, re.M)),
        "quiz_anchors": len(bank),
        "questions": len(questions),
        "choice_questions": sum(bool(item.get("opts")) for item in questions),
        "checkpoint_questions": len(bank.get(CHECKPOINT_ANCHOR) or []),
    }


async def render_and_check(
    base: Path, node_id: str, index: int, emit: Emit
) -> tuple[bool, list[dict[str, str]]]:
    """检查门禁：`sm-validate lesson` 校验课件源文件（格式 + 锚点对账 + 图片存在性）。

    渲染由导出应用承担（上游 `sm-export`，按需触发），产课链没有独立渲染步骤。
    阻断问题按归属表转打回轮；exit 1（CLI 自身错误）按"门禁跑不起来"兜底为一条总控问题。
    """
    source_rel = lesson_rel(index, node_id, "md")
    page = base / source_rel
    await emit({"event": "stage", "stage": "检查", "status": "start"})
    problems = checkpoint_problems(base, index, node_id)
    research = course_research.load(base) if index == 1 else None
    if research and (research.python_setup or research.entry_diagnostic):
        try:
            content = page.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            content = ""
        if research.python_setup and not (re.search(r"下载|\bdownload\b", content, re.IGNORECASE)
                and re.search(r"安装|\binstall\b", content, re.IGNORECASE)
                and ("--version" in content or re.search(r"(?:python3?|py)\s+-V\b", content))
                and re.search(r"\bprint\s*\(", content) and ".py" in content):
            problems.append({"path": source_rel, "line": "", "owner": "讲解",
                             "message": "Python 首课须包含下载和安装步骤、版本验证命令，以及保存并运行 print 脚本的例子。"})
        if research.entry_diagnostic and not re.search(r"^##\s+(?:起点自测|entry check|baseline check)\b", content, re.I | re.M):
            problems.append({"path": source_rel, "line": "", "owner": "讲解",
                             "message": "有基础首课须包含「起点自测」小节、通过标准和卡住时的回顾提示。"})
    if problems:
        await emit({"event": "stage", "stage": "检查", "status": "fail", "problems": problems})
        return False, problems
    if not engine_node.available():
        problems = [
            {
                "path": source_rel,
                "line": "",
                "message": "node 引擎未就绪（先在 engine-node 里跑 `node setup.mjs`）",
                "owner": "总控",
            }
        ]
        await emit({"event": "stage", "stage": "检查", "status": "fail", "problems": problems})
        return False, problems
    try:
        report = await asyncio.to_thread(engine_node.validate_lesson, page, base)
    except engine_node.EngineNodeError as exc:
        problems = [
            {"path": source_rel, "line": "", "message": f"node 检查器失败：{exc}", "owner": "总控"}
        ]
        await emit({"event": "stage", "stage": "检查", "status": "fail", "problems": problems})
        return False, problems
    if report.get("blocking"):
        problems: list[dict[str, str]] = []
        for problem in report.get("problems") or []:
            if not problem.get("blocking"):
                continue
            item = {
                "path": _relativize(str(problem.get("file") or source_rel), base),
                "line": str(problem.get("line") or ""),
                "message": str(problem.get("message") or ""),
            }
            item["owner"] = _owner_of_problem(item)
            problems.append(item)
        await emit({"event": "stage", "stage": "检查", "status": "fail", "problems": problems})
        return False, problems
    quiz_path = page.with_suffix(".quiz.json")
    try:
        review = review_lesson(page.read_text(encoding="utf-8"),
                               read_quiz_file(quiz_path) if quiz_path.is_file() else {})
    except (OSError, ValueError):
        review = [{"code": "review_unavailable"}]
    if review:
        await emit({"event": "quality_review", "findings": review})
    await emit({"event": "stage", "stage": "检查", "status": "done"})
    return True, []




def _evidence_block(problems: list[dict[str, str]]) -> str:
    lines = [
        f"- {p.get('path')}:{p.get('line')} {p.get('message')}" for p in problems
    ]
    return "\n".join(lines)


# ---------- 产课链（单节点） ----------


async def run_produce(
    base: Path,
    slug: str,
    node_id: str,
    provider: dict[str, Any],
    emit: Emit,
    *,
    regenerate: bool = False,
    resume_content: str | None = None,
    use_role_tools: bool = True,
) -> None:
    """产课链。事件：stage / retry / handoff / done / error。

    `regenerate=True`（工具层显式强制重做）时，讲解/出题角色不得以既有产物充当本轮交付。
    """
    audit.bind(f"produce-{slug}-{node_id}")
    nodes = _curriculum_of(base, slug)
    node = next((n for n in nodes if n.get("id") == node_id), None)
    if node is None:
        await emit({"event": "error", "message": f"节点不存在：{node_id}"})
        return
    index = nodes.index(node) + 1
    existing = {name for name in (
        lesson_rel(position, item["id"], "md") for position, item in enumerate(nodes, 1)
    ) if (base / name).is_file()}
    has_own = lesson_rel(index, node_id, "md") in existing
    if not has_own and any(lesson_rel(position, item["id"], "md") not in existing
                           for position, item in enumerate(nodes[:index - 1], 1)):
        # 上游检查器要求课件编号连续（checker：不能跳号）；产课按大纲顺序推进
        await emit(
            {
                "event": "error",
                "message": f"按大纲顺序产课：本节点排位 {index}，但已有 {len(existing)} 份课件——先产出前面的节点。",
            }
        )
        return
    kind = str(node.get("kind") or "概念")
    # 每次产课独立暂存目录：同节点并发（重复点按/多标签页）不再共享 .stage/<角色>，
    # 收尾也不再 rmtree 整个 .stage 而误删另一路在飞的交付。
    stage_root = base / ".stage" / f"{node_id}-{uuid.uuid4().hex[:8]}"

    try:

        if kind == "实验":
            await emit({"event": "stage", "stage": "出题", "status": "start"})
            values = experiment_values(base, slug, node, index)
            env = await dispatch(
                provider, "produce_experiment", values, fixture_experiment_envelope, emit,
                base=base, node_id=node_id, index=index, stage_dir=stage_root,
                regenerate=regenerate, kind=kind, use_role_tools=use_role_tools,
            )
            if env is None:
                return
            page_rel = lesson_rel(index, node_id, "md")
            moved = await _write_and_promote(
                stage_root / "practice-evaluator", base, env,
                required=required_artifacts("produce_experiment", index, node_id, kind),
            )
            if moved is None or page_rel not in moved:
                await emit(
                    {
                        "event": "error",
                        "message": f"实验材料交付里没有说明页（相对路径不符）——{_delivered_digest(env)}",
                    }
                )
                return
            await emit({"event": "stage", "stage": "出题", "status": "done", "artifacts": moved})
            values_for_retry = lambda: experiment_values(base, slug, node, index)  # noqa: E731
        else:
            content_rel = lesson_rel(index, node_id, "md")
            values = content_values(base, slug, node, index)
            content_file = base / content_rel
            role_spec, missing = prompts.inject_role("produce_content")
            input_hash = hashlib.sha256((values + "\0" + role_spec).encode()).hexdigest()

            def content_checkpoint() -> str:
                return input_hash + ":" + hashlib.sha256(content_file.read_bytes()).hexdigest()

            reuse = (not regenerate and not missing and resume_content and content_file.is_file()
                     and resume_content == content_checkpoint())
            if not reuse:
                await emit({"event": "stage", "stage": "讲解", "status": "start"})
                env = await dispatch(
                    provider, "produce_content", values, fixture_content_envelope, emit,
                    base=base, node_id=node_id, index=index, stage_dir=stage_root,
                    regenerate=regenerate, kind=kind, use_role_tools=use_role_tools,
                )
                if env is None:
                    return
                moved = await _write_and_promote(
                    stage_root / "learning-coach", base, env, required=(content_rel,)
                )
                if moved is None or content_rel not in moved:
                    await emit(
                        {
                            "event": "error",
                            "message": f"讲解交付里没有课件内容文件（相对路径不符）——{_delivered_digest(env)}",
                        }
                    )
                    return


                await emit({"event": "stage", "stage": "讲解", "status": "done", "artifacts": moved,
                            "content_checkpoint": content_checkpoint()})
            else:
                await emit({"event": "stage", "stage": "讲解", "status": "done", "artifacts": [content_rel]})

            await emit({"event": "stage", "stage": "出题", "status": "start"})
            content = (base / content_rel).read_text(encoding="utf-8")
            env = await dispatch(
                provider,
                "produce_quiz",
                quiz_values(base, slug, node, index, content),
                fixture_quiz_envelope,
                emit,
                base=base,
                node_id=node_id,
                index=index,
                stage_dir=stage_root,
                regenerate=regenerate, kind=kind, use_role_tools=use_role_tools,
            )
            if env is None:
                return
            quiz_rel = lesson_rel(index, node_id, "quiz.json")
            moved = await _write_and_promote(
                stage_root / "practice-evaluator", base, env,
                required=required_artifacts("produce_quiz", index, node_id, kind),
            )
            if moved is None or quiz_rel not in moved:
                await emit(
                    {
                        "event": "error",
                        "message": f"出题交付里没有题库文件（相对路径不符）——{_delivered_digest(env)}",
                    }
                )
                return
            await emit({"event": "stage", "stage": "出题", "status": "done", "artifacts": moved})

        def with_kind(problems: list[dict[str, str]]) -> list[dict[str, str]]:
            return [{**p, "owner": problem_owner_for_node(p, kind)} for p in problems]

        ok, problems = await render_and_check(base, node_id, index, emit)
        problems = with_kind(problems)
        round_no = 0
        rechecks = 0
        while not ok and round_no < MAX_RETRIES:
            owners = sorted({str(p.get("owner") or "总控") for p in problems})
            if not any(owner in ("讲解", "出题") for owner in owners):
                rechecks += 1
                await emit({"event": "stage", "stage": "总控复检", "status": "start",
                            "message": "补齐公共资源后复检，未派工修改课件"})
                ok, problems = await render_and_check(base, node_id, index, emit)
                problems = with_kind(problems)
                await emit({"event": "stage", "stage": "总控复检", "status": "done" if ok else "fail"})
                break
            round_no += 1
            await emit({"event": "retry", "round": round_no, "owners": owners, "problems": problems})

            if kind != "实验" and "讲解" in owners:
                evidence = content_values(base, slug, node, index)
                current = base / lesson_rel(index, node_id, "md")
                if current.exists():
                    evidence += "\n\n【上一稿全文】\n" + current.read_text(encoding="utf-8")
                evidence += "\n\n【上一稿渲染/检查报错（逐行原文，改到没有为止）】\n" + _evidence_block(
                    [p for p in problems if p.get("owner") == "讲解"]
                )
                env = await dispatch(
                    provider, "produce_content", evidence, fixture_content_envelope, emit,
                    base=base, node_id=node_id, index=index, stage_dir=stage_root,
                    regenerate=True, kind=kind, use_role_tools=use_role_tools,
                )
                if env is None:
                    return
                moved = await _write_and_promote(
                    stage_root / "learning-coach", base, env,
                    required=required_artifacts("produce_content", index, node_id),
                )
                if moved is None:
                    await emit(
                        {
                            "event": "error",
                            "message": f"讲解重派交付里没有课件内容文件——{_delivered_digest(env)}",
                        }
                    )
                    return

            # 内容重写会动锚点，出题必须跟着重派；只有出题归属的问题时单独重派
            quiz_needed = "出题" in owners or (kind != "实验" and "讲解" in owners)
            if quiz_needed:
                content_now = (
                    (base / lesson_rel(index, node_id, "md")).read_text(encoding="utf-8")
                    if (base / lesson_rel(index, node_id, "md")).exists()
                    else None
                )
                if kind == "实验":
                    base_values = experiment_values(base, slug, node, index)
                else:
                    base_values = quiz_values(
                        base, slug, node, index, content_now or _experiment_brief_fallback(node)
                    )
                evidence = base_values + "\n\n【上一稿渲染/检查报错（逐行原文，改到没有为止）】\n" + _evidence_block(
                    [p for p in problems if p.get("owner") in ("出题", "总控")]
                )
                route = "produce_experiment" if kind == "实验" else "produce_quiz"
                factory = fixture_experiment_envelope if kind == "实验" else fixture_quiz_envelope
                env = await dispatch(
                    provider, route, evidence, factory, emit,
                    base=base, node_id=node_id, index=index, stage_dir=stage_root,
                    regenerate=True, kind=kind, use_role_tools=use_role_tools,
                )
                if env is None:
                    return
                moved = await _write_and_promote(
                    stage_root / "practice-evaluator", base, env,
                    required=required_artifacts(route, index, node_id, kind),
                )
                if moved is None:
                    await emit(
                        {
                            "event": "error",
                            "message": f"{DISPATCH_OWNERS.get(route, '出题')}重派交付里没有目标产物——{_delivered_digest(env)}",
                        }
                    )
                    return

            ok, problems = await render_and_check(base, node_id, index, emit)
            problems = with_kind(problems)

        if not ok:
            artifacts = [
                lesson_rel(index, node_id, ext)
                for ext in (("md",) if kind == "实验" else ("md", "quiz.json"))
            ]
            ticket = tickets_svc.create_ticket(
                kind="produce",
                slug=slug,
                node_id=node_id,
                base_label="draft" if is_draft(base) else "workspace",
                problems=problems,
                artifacts=artifacts,
                workspace=None if is_draft(base) else str(workspace_of_subject(base).resolve()),
            )
            await emit({"event": "handoff", "ticket": ticket})
            await emit(
                {
                    "event": "error",
                    "message": "本次课件未通过自动检查，可以继续生成。",
                    "code": "quality_check_failed", "problems": problems,
                    "repair_rounds": round_no, "rechecks": rechecks, "ticket_id": ticket["id"],
                }
            )
            return

        # html 是已退役的产物形态（node 引擎不渲染单课页，阅读走导出），不再列进产物清单
        artifacts = [lesson_rel(index, node_id, "md")]
        if kind != "实验":
            artifacts.insert(1, lesson_rel(index, node_id, "quiz.json"))
        await emit({"event": "done", "node_id": node_id, "artifacts": artifacts})
    finally:
        roles.clear_stage(stage_root)
        try:
            stage_root.parent.rmdir()  # 只在本路暂存用完后清理空的 .stage 父目录
        except OSError:
            pass


def _experiment_brief_fallback(node: dict[str, Any]) -> str:
    return f"（课件内容文件缺失；节点：{node.get('title', '')} / {node.get('objective', '')}）"


# ---------- 工单动作（转人工后的重试 / 复检，§5.1 C 行拍板④） ----------


async def run_ticket_recheck(ticket_id: str, emit: Emit) -> None:
    """重新检查：用户可能已在外部改完文件，只重跑渲染+检查（建课工单则重跑门禁）。"""
    ticket = tickets_svc.get_ticket(ticket_id)
    if ticket is None:
        await emit({"event": "error", "message": f"工单不存在：{ticket_id}"})
        return
    base = tickets_svc.ticket_dir_base(ticket)
    from .build import run_curriculum_gate as build_gate

    if ticket.get("kind") == "build":
        curriculum = draft_svc.draft_curriculum(str(ticket["slug"]))
        if curriculum is None:
            await emit({"event": "error", "message": "草稿大纲缺失，无法复检"})
            return
        problems = await build_gate(curriculum)
        ok = not problems
    else:
        node_id = str(ticket.get("node_id") or "")
        nodes = _curriculum_of(base, str(ticket["slug"]))
        node = next((n for n in nodes if n.get("id") == node_id), None)
        if node is None:
            await emit({"event": "error", "message": f"节点不存在：{node_id}"})
            return
        # 判定只看 ok：非零退出但解析不出问题时 render_and_check 已回填兜底问题；
        # 不能再用 `if problems:` 判定，否则 problems 为空会被误判「复检通过」关单。
        ok, problems = await render_and_check(base, node_id, nodes.index(node) + 1, emit)
    if not ok:
        tickets_svc.update_ticket(ticket_id, status="待处理", problems=problems)
        await emit({"event": "error", "message": f"复检未通过，仍有 {len(problems)} 处问题（已回填工单）。"})
        return
    tickets_svc.update_ticket(ticket_id, status="已解决", problems=[])
    await emit({"event": "done", "stage": "recheck", "message": "复检通过，工单已关闭。"})


async def run_ticket_retry(
    ticket_id: str,
    provider: dict[str, Any],
    emit: Emit,
    hint: str | None = None,
) -> None:
    """重试：按工单归属重派对应角色（附报错原文与可选补充说明），再过质检。"""
    from .llm import is_fixture_mode

    ticket = tickets_svc.get_ticket(ticket_id)
    if ticket is None:
        await emit({"event": "error", "message": f"工单不存在：{ticket_id}"})
        return
    if ticket.get("retries", 0) >= MAX_RETRIES:
        await emit({"event": "error", "message": "重试次数已用完：请改用快改/外部编辑后「重新检查」，或放弃本次。"})
        return
    tickets_svc.update_ticket(ticket_id, status="重试中", retries=int(ticket.get("retries", 0)) + 1)
    slug = str(ticket["slug"])
    base = tickets_svc.ticket_dir_base(ticket)
    # 每次重试独立暂存目录：并发/连续重试不共享 .stage/<角色>，收尾也不误删别的在飞交付。
    stage_root = base / ".stage" / ticket_id
    hint_block = f"\n\n【学习者补充说明】{hint}" if hint else ""

    async def _park(message: str | None = None) -> None:
        """放弃本次重试：状态回置「待处理」（不再是卡死的「重试中」）。"""
        tickets_svc.update_ticket(ticket_id, status="待处理")
        if message:
            await emit({"event": "error", "message": message})

    try:
        if ticket.get("kind") == "build":
            from .build import curriculum_values, interview_of, run_curriculum_gate as build_gate

            if draft_svc.get_draft(slug) is None:
                # 草稿已被落点/删除：绝不 save_draft_curriculum 复活幽灵草稿（否则
                # 报告「重试通过」而真实工作区科目纹丝不动）。留待处理供用户复检/放弃。
                await _park(f"草稿已不存在（可能已落点确认）：{slug}。请改用「重新检查」或放弃本次。")
                return
            values = curriculum_values(base, interview_of(base))
            values += "\n\n【上一稿门禁报错（逐条原文，改到没有为止）】\n" + _evidence_block(
                ticket.get("problems") or []
            ) + hint_block
            if is_fixture_mode():
                envelope = fixture_curriculum_envelope(values)
            else:
                try:
                    envelope = await roles.dispatch_role(provider, "generate", values, fixture_kind="generate")
                except ValueError as exc:
                    await _park(str(exc))
                    return
            data = envelope.get("data") if isinstance(envelope, dict) else None
            if not isinstance(data, dict) or not isinstance(data.get("nodes"), list):
                await _park("大纲派工没有交回课程 JSON（data 键）")
                return
            problems = await build_gate(data)
            if problems:
                tickets_svc.update_ticket(ticket_id, status="待处理", problems=problems)
                await emit({"event": "error", "message": f"重试后门禁仍未通过（{len(problems)} 处），已回填工单。"})
                return
            draft_svc.save_draft_curriculum(slug, data)
        else:
            node_id = str(ticket.get("node_id") or "")
            nodes = _curriculum_of(base, slug)
            node = next((n for n in nodes if n.get("id") == node_id), None)
            if node is None:
                await _park(f"节点不存在：{node_id}")
                return
            index = nodes.index(node) + 1
            kind = str(node.get("kind") or "概念")
            retry_problems = [
                {**p, "owner": problem_owner_for_node({**p, "owner": _owner_of_problem(p)}, kind)}
                for p in ticket.get("problems") or []
            ]
            ticket = {**ticket, "problems": retry_problems}
            owners = {str(p.get("owner") or "总控") for p in retry_problems}
    
            if kind != "实验" and "讲解" in owners:
                evidence = content_values(base, slug, node, index) + hint_block
                current = base / lesson_rel(index, node_id, "md")
                if current.exists():
                    evidence += "\n\n【上一稿全文】\n" + current.read_text(encoding="utf-8")
                evidence += "\n\n【上一稿渲染/检查报错（逐行原文，改到没有为止）】\n" + _evidence_block(
                    [p for p in ticket.get("problems") or [] if p.get("owner") == "讲解"]
                )
                env = await dispatch(
                    provider, "produce_content", evidence, fixture_content_envelope, emit,
                    base=base, node_id=node_id, index=index, stage_dir=stage_root,
                    regenerate=True, kind=kind,
                )
                if env is None:
                    await _park()  # dispatch 已 emit error，这里只把状态从「重试中」拉回
                    return
                moved = await _write_and_promote(
                    stage_root / "learning-coach", base, env,
                    required=required_artifacts("produce_content", index, node_id),
                )
                if moved is None:
                    # 重派没有合法目标交付：不 promote 杂散文件，工单停留「待处理」，绝不假解决。
                    await _park(f"讲解重派交付里没有课件内容文件——{_delivered_digest(env)}")
                    return

            content_now = (
                (base / lesson_rel(index, node_id, "md")).read_text(encoding="utf-8")
                if (base / lesson_rel(index, node_id, "md")).exists()
                else None
            )
            if kind == "实验":
                route, factory = "produce_experiment", fixture_experiment_envelope
                base_values = experiment_values(base, slug, node, index)
            else:
                route, factory = "produce_quiz", fixture_quiz_envelope
                base_values = quiz_values(
                    base, slug, node, index, content_now or _experiment_brief_fallback(node)
                )
            evidence = base_values + hint_block + "\n\n【上一稿渲染/检查报错（逐行原文，改到没有为止）】\n" + _evidence_block(
                [p for p in ticket.get("problems") or [] if p.get("owner") in ("出题", "总控")]
            )
            env = await dispatch(
                provider, route, evidence, factory, emit,
                base=base, node_id=node_id, index=index, stage_dir=stage_root,
                regenerate=True, kind=kind,
            )
            if env is None:
                await _park()
                return
            moved = await _write_and_promote(
                stage_root / "practice-evaluator", base, env,
                required=required_artifacts(route, index, node_id, kind),
            )
            if moved is None:
                # 同上：缺目标产物的重派不算重试成功，工单停留「待处理」。
                await _park(
                    f"{DISPATCH_OWNERS.get(route, '出题')}重派交付里没有目标产物——{_delivered_digest(env)}"
                )
                return

            ok, problems = await render_and_check(base, node_id, index, emit)
            if not ok:
                tickets_svc.update_ticket(ticket_id, status="待处理", problems=problems)
                await emit({"event": "error", "message": f"重试后质检仍未通过（{len(problems)} 处），已回填工单。"})
                return

        tickets_svc.update_ticket(ticket_id, status="已解决", problems=[])
        await emit({"event": "done", "stage": "retry", "message": "重试通过，工单已关闭。"})
    except Exception:
        # 任何未预期异常都不能把工单永久留在「重试中」；放回待处理再向上抛给 SSE 层
        tickets_svc.update_ticket(ticket_id, status="待处理")
        raise
    finally:
        roles.clear_stage(stage_root)
        try:
            stage_root.parent.rmdir()
        except OSError:
            pass
