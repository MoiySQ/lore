"""生产角色派工基建（§5.1 C 行 2026-10-03 拍板①③④）。

子代理 = 后端无工具单次 LLM 调用：system = 角色 SKILL.md 全文 + 派工适配
（prompts.inject_role），user = 派工值。多文件交付走 JSON envelope
{files:[{path,content}], data, report}，由本模块解析并逐字落盘到
`.stage/<角色>-<节点>/deliver/`，再由编排方搬正式位——一份产物只过作者之手。
"""
from __future__ import annotations

import json
import re
import shutil
from pathlib import Path
from typing import Any

from fastapi import HTTPException

from . import audit
from . import prompts
from . import model_calling
from .llm import extract_json
from .tools import safe_write_target, unsafe_relative_reason

ENVELOPE_MISSING = "角色回复不是规定的 JSON envelope（缺 files/data/report 任一结构）"


class TruncatedDelivery(ValueError):
    """The model stopped inside a file or before closing its delivery envelope."""


# 打回归属：产物路径模式 → 角色（机械映射，§5.1 C 行拍板④；不实现第二份规则，
# 这里只把 learning-system「课件三份产物的归属」表翻译成路径模式）。
OWNERSHIP: list[tuple[str, str]] = [
    (r"lessons/[^/]*\.quiz\.json$", "出题"),
    (r"^lab/", "出题"),
    (r"lessons/.+\.md$", "讲解"),
    (r"^curriculum\.yaml$", "课设"),
]


def owner_of(rel_path: str) -> str:
    normal = rel_path.replace("\\", "/")
    for pattern, owner in OWNERSHIP:
        if re.search(pattern, normal):
            return owner
    return "总控"


def parse_envelope(text: str) -> dict[str, Any]:
    """解析角色回复的 JSON envelope；结构不合规抛 ValueError（编排方转为打回证据）。

    兼容一种真实模型行为：回复根对象**直接就是**产物 JSON（如大纲 {'nodes','edges'}），
    没有 envelope 外壳——归位到 `data` 键，等价于 files 为空的交付。
    """
    data = extract_json(text)
    if not isinstance(data, dict) and text.lstrip().startswith("{") and not re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
        # Some models put literal newlines in the Markdown file strings.
        try:
            data = json.loads(text, strict=False)
        except json.JSONDecodeError:
            pass
    if not isinstance(data, dict):
        raise ValueError(ENVELOPE_MISSING)
    files = data.get("files")
    if files is None and data.get("data") is None:
        if "nodes" in data or "edges" in data:
            return {"files": [], "data": data, "report": {}}
        raise ValueError(ENVELOPE_MISSING)
    if files is not None and not isinstance(files, list):
        raise ValueError(ENVELOPE_MISSING)
    return data


def envelope_files(envelope: dict[str, Any]) -> list[dict[str, str]]:
    """合规性检查后的文件清单：path 非空、content 是字符串；非法项抛 ValueError。"""
    files = envelope.get("files") or []
    cleaned: list[dict[str, str]] = []
    for item in files:
        if not isinstance(item, dict):
            raise ValueError("envelope 的 files 数组里有非对象项")
        path = str(item.get("path") or "").strip()
        content = item.get("content")
        if not path or not isinstance(content, str):
            raise ValueError(f"envelope 文件项缺 path 或 content：{path!r}")
        reason = unsafe_relative_reason(path, for_write=True)
        if reason:
            raise ValueError(f"envelope 文件路径越出科目目录：{path}（{reason}）")
        cleaned.append({"path": path, "content": content})
    return cleaned


def write_deliver(stage_dir: Path, files: list[dict[str, str]]) -> list[Path]:
    """逐字落 deliver/（.stage/<角色>-<节点>/deliver/<相对路径>），返回落盘绝对路径。"""
    written: list[Path] = []
    for item in files:
        target = safe_write_target(stage_dir / "deliver", item["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(item["content"], encoding="utf-8", newline="\n")
        written.append(target)
    return written


def promote_deliver(stage_dir: Path, base: Path, files: list[dict[str, str]]) -> list[str]:
    """deliver/ → 正式位（cp 原样搬），返回搬入的相对路径清单。"""
    deliver = stage_dir / "deliver"
    moved: list[str] = []
    for item in files:
        source = safe_write_target(deliver, item["path"])
        target = safe_write_target(base, item["path"])
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, target)
        moved.append(item["path"])
    return moved


def clear_stage(stage_dir: Path) -> None:
    shutil.rmtree(stage_dir, ignore_errors=True)


def dispatch_spec(route: str, values: str, *, course_budget: bool) -> tuple[str, list[str]]:
    """Select the same role text for generation and content checkpoint validation."""
    if course_budget and route == "produce_content" and values.startswith("【对话课程讲解】"):
        return prompts.inject_role("course_lesson")
    if course_budget and route == "produce_quiz" and "【分层出题】" in values:
        return prompts.inject_role("course_quiz")
    return prompts.inject_role(route)


async def dispatch_role(
    provider: dict[str, Any],
    route: str,
    values: str,
    fixture_kind: str | None = None,
    *,
    course_budget: bool = False,
) -> dict[str, Any]:
    """派一次角色：注入全文 + 值，单次调用，返回解析后的 envelope。

    技能规范缺失 503；envelope 不合规抛 ValueError（带上游回复头部摘要，供打回）。
    """
    system_text, missing = dispatch_spec(route, values, course_budget=course_budget)
    if missing:
        raise HTTPException(503, f"角色技能规范缺失：{'、'.join(missing)}")
    if course_budget and route == "generate":
        system_text += (
            "\n【桌面课程规划约定】保留上文的教学原则，以下桌面格式取代上文的课型、字段、实验课数量与交付流程。"
            "只返回本轮指定的 JSON，不写文件、工具调用、校验报告或讲练侧重。"
            "验收节点统一为实操，不用实验。首课直接动手，从独立交付和阶段验收倒推，不单设绪论。"
        )
    if course_budget and route == "produce_quiz":
        if "【分层出题】" in values:
            system_text += ('\n题库文件的 content 是对象。普通锚点对应三题，单选题示意：'
                            '{"tier":"快速自测","q":"题干","opts":["甲","乙","丙"],"ans":1,"hint":"提示","why":"解析"}。'
                            '不要为不同题型统一补空字段。')
            if "【独立验收】" in values:
                system_text += ('\n普通锚点和独立验收是同一个 content 内的两个并列键。按此嵌套结构填入真实题目：'
                                '{"path":"题库路径","content":{"普通锚点":[{},{},{}],"独立验收":[{}]}}。'
                                '独立验收对应的数组只有一题，严格使用以下结构：'
                                '[{"kind":"开放题","q":"独立任务及完整输入","hint":"提示","why":"解析",'
                                '"answer":"参考成果","criteria":"证据一\\n证据二"}]。')
            if "【实操材料交付" in values:
                system_text += "\nfiles 至少四项，按清单交齐题库、任务、参考解和更新后的实操总表。"
            if "【编程实操】" in values:
                system_text += (
                    "\n第二题字段示例，仅示意结构，按本课语言、能力和新样本重写。题面只给输入，不给解法。"
                    """{"tier":"独立实操","kind":"开放题","q":"给定 a = 2 和 b = 5，自己写程序，只打印两数之和。","hint":"想想如何合并两个数量。","why":"两数相加得到 7。","answer":"7","criteria":"只输出一个整数，精确匹配。","expected_output":"7","sample_code":"a, b = 2, 5\\nprint(a + b)","language":"python"}"""
                )
        system_text += (
            "\n【桌面随堂自测约定】按本次任务指定的锚点、分层数量、题型和文件格式交付。普通锚点"
            "优先单选或编程运行结果题。后者用开放题字段保存，由程序精确比对纯文本输出，"
            "不接受额外的引号、代码围栏或空格，不要求另交代码或自评。独立验收另按验收规范处理。"
            "只生成需要交付的题目，不展开备选方案，report 尽量简短。"
        )
    messages = [
        {"role": "system", "content": system_text},
        {"role": "user", "content": values},
    ]
    audit.record("dispatch", route=route, fixture_kind=fixture_kind, values=values)
    # 角色派工是长调用（建课/产课单次实测可达数分钟）：显式给编排墙钟，
    # 不用 llm 的默认 300s（llm owner 支持 max_seconds，到点抛 LLMDeadlineExceeded 不重试）。
    from .agent import ORCH_MAX_SECONDS

    role = route if route in model_calling.ROLE_POLICIES else "dispatch"
    max_seconds = ORCH_MAX_SECONDS
    if course_budget:
        # Multi-file practical quizzes can spend nearly 300s before the first output token.
        practical_quiz = route == "produce_quiz" and "【实操材料交付" in values
        budget = 420 if route in {"generate", "course_blueprint", "course_stage"} or practical_quiz else 300
        max_seconds = min(ORCH_MAX_SECONDS, budget) if ORCH_MAX_SECONDS > 0 else budget
    raw = await model_calling.generate_json(
        provider,
        messages,
        role,
        max_seconds=max_seconds,
        fixture_kind=fixture_kind,
    )
    audit.record("dispatch_reply", route=route, raw=raw)
    try:
        return parse_envelope(raw)
    except ValueError as exc:
        if course_budget and route in {"produce_content", "produce_quiz", "course_section", "course_review"}:
            body = raw.strip()
            if body.startswith("{"):
                try:
                    json.loads(body, strict=False)
                except json.JSONDecodeError as error:
                    # Only the outer brace may be missing. Never complete a string,
                    # an array of findings or a file. Callers still validate data.
                    if route in {"course_section", "course_review"} and error.pos == len(body) and body.endswith("}"):
                        try:
                            complete = json.loads(body + "}")
                        except json.JSONDecodeError:
                            pass
                        else:
                            key, kind = ("body", str) if route == "course_section" else ("findings", list)
                            if (isinstance(complete, dict) and complete.get("files") == []
                                    and isinstance(complete.get("data"), dict)
                                    and isinstance(complete["data"].get(key), kind)):
                                return complete
                    if error.pos == len(body) or error.msg.startswith("Unterminated string"):
                        raise TruncatedDelivery("模型回复在文件交付完成前中断。") from None
        head = (raw or "").strip()[:200]
        raise ValueError(f"{exc}；上游回复开头：{head}") from None
