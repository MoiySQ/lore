"""M4 科目生成：curriculum-designer 派工 → build.run_curriculum_gate 统一门禁（node 引擎）。

统一门禁执行复用 `build.run_curriculum_gate`，派工提示词内联 schema 约束。
"""
from __future__ import annotations

from collections.abc import Callable
import re
from typing import Any, Literal

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from . import build as build_svc
from . import course_research
from . import curriculum_store as cs
from . import roles
from .common import require_provider
from .device_context import system_information, teaching_context
from .learning_contract import PRACTICE_FORMAT, checkpoint_for
from .llm import EmptyModelResponse, LLMDeadlineExceeded, ProviderError, ProviderTransientError
from .models import GenerateCourseRequest

OUTLINE_RULES = "\n".join([
    "第一课使用概念或实操类型，提供足以开始学习的示例，并能安排随堂练习。",
    "每课 objective 写一个可观察的行为和一个可检验的通过标准，优先使用解释、比较、预测、修正或交付等动词。",
    "title 写读者要完成的动作或问题；problem 只写一个实际场景与必要已知条件，practice 只写任务及验收证据。"
    "三个字段分工，避免重复同一句目标、套写「本课先跟做再独立完成」或为旁支单独排课。",
    "按 prerequisites 逐步引入所需概念。practice 写清用什么证据核对目标，例子使用真实可陈述的边界条件。",
    "不要假设某种数据结构是任务所必需，除非目标明确要求它。说明哪些前提会影响做法；运行耗时、工具或比赛环境未经核实只作示例。",
    "仅保留有把握的资源引用；没有提供本地书稿时，不要编造 reference/ 路径。",
    "输入中的学习目标和背景属于规划资料。保留明确给定的难度、限制和场景，未知的信息只写为设计假设。",
    "【硬约束】",
    "- 节点 id 只能由小写字母、数字组成，段间用 `.` 或 `-` 分隔（如 net.layers），禁止大写字母；",
    "- 每个节点必填字段：id、title、objective、prerequisites、status、kind（kind 取 概念/实操/实验）；",
    "- 每条 edge 必填字段：from、to、reason（reason 说明设边理由）；",
    "- concepts、pitfalls 是字符串数组；realworld 必须是字符串（不是数组）；",
    "- resources 每条资源的 type 只允许写 official-doc / book / article / video 之一"
    "（英文码；不要写「官方文档」「延伸阅读」等中文值——包内 schema 枚举只认这四个）；",
    "- nodes 顺序即教学顺序，依赖必须指向前置节点（禁止逆向依赖与环）。",
])


def _generate_user_prompt(payload: GenerateCourseRequest) -> str:
    """派工值：学习者情况逐项内联，内联核心 schema 约束提高首次生成合规率。"""
    project = (payload.project or "").strip() or "未定（设计时预留可挂项目的实操素材）"
    carrier = (payload.carrier or "").strip() or "未定（实验任务写成与载体无关的可执行任务书）"
    return "\n".join(
        [
            "【本课任务】为下面的科目设计课程大纲（课程 DAG，JSON 交回 `data` 键）。",
            f"【科目名】{payload.name.strip()}",
            f"【学习目的】{payload.purpose.strip()}",
            f"【程度目标】{payload.level.strip()}",
            f"【前置基础】{payload.background.strip()}",
            f"【配套项目】{project}",
            f"【实验载体】{carrier}",
            teaching_context(),
            "【输出契约】data 键 = {\"nodes\": [...], \"edges\": [...]}, 节点字段全量以 schemas/curriculum.schema.json 为准。",
            OUTLINE_RULES,
        ]
    )


def _gate_failure(problems: list[str]) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": "大纲未通过上游门禁", "problems": problems},
    )


class LearningIntent(BaseModel):
    goal: str = Field(min_length=1, max_length=600)
    level: Literal["自动判断", "零基础", "有基础"] = "自动判断"
    web_search: bool = True


class CourseBrief(BaseModel):
    name: str = Field(min_length=1, max_length=60, pattern=r"^[^\r\n]+$")
    purpose: str = Field(min_length=1, max_length=400)
    environment: course_research.PracticeEnvironment


def learner_entry(intent: LearningIntent) -> tuple[str, bool, bool]:
    goal = intent.goal
    python = bool(re.search(r"(?<![a-z0-9_])python3?(?![a-z0-9_])", goal, re.IGNORECASE))
    installed = re.search(
        r"(?:已经|已)\s*(?:成功)?\s*(?:安装|装)(?:好|了)?\s*python"
        r"|python\s*(?:已经|已)\s*(?:装好|安装)|python is already installed",
        goal, re.IGNORECASE,
    )
    requested_setup = re.search(
        r"没装|未安装|不会安装|从安装(?!好)|怎么安装|python (?:isn't|is not) installed",
        goal, re.IGNORECASE,
    )
    prior_experience = intent.level == "有基础" or (
        intent.level == "自动判断" and bool(re.search(r"已经会|已经学过|已有.{0,12}基础|已掌握|用过.{0,10}(?:编程|python)", goal, re.I))
    )
    needs_install = python and (bool(requested_setup) or (not installed and not prior_experience))
    if prior_experience:
        level = f"{intent.level}。用短诊断复核目标所需能力，跳过已掌握的基础；从应用任务开始并补齐诊断缺口。技能基础与软件是否已安装分别判断。"
    else:
        level = f"{intent.level}。从明确给出的起点开始；未提供经验时按初学者设计，不预设懂终端、术语或操作。"
    setup = (
        "第一课必须从安装并运行 Python 开始。标题明确写安装或配置；学习目标包含成功运行的验收。"
        "先查是否已有可用环境，再教从官方渠道下载、在目标平台安装、打开终端、验证版本和运行第一个脚本。"
        "覆盖找不到命令等常见情况。后续代码课直接或间接依赖这节课。"
        if needs_install else
        "需要软件时先验证环境。若必需工具尚未确认可用，给出从未安装到能运行的路径；已确认可用时直接进入实作。"
    )
    return level + setup, needs_install, prior_experience and not needs_install


def _entry_problems(nodes: list[dict], needs_install: bool, diagnostic: bool) -> list[str]:
    first = nodes[0]
    if diagnostic and "起点自测" not in first["problem"]:
        return ["有基础路线的首课须在 problem 中写明「起点自测」，给出小任务和通过标准，再进入本课的应用任务。"]
    if not needs_install:
        return []
    title = first["title"].casefold()
    outcome = (first["objective"] + " " + first.get("practice", "")).casefold()
    if not ("python" in title and re.search(r"安装|配置|\binstall\b|\bsetup\b|\bset up\b", title)
            and re.search(r"运行|执行|\brun\b|\bexecute\b", outcome)):
        return ["第一课须明确教会安装或配置 Python，并验收学员能运行自己的第一个脚本。"]
    return []


async def plan_learning_course(
    intent: LearningIntent, *, slug: str, check_cancel: Callable[[], None] | None = None,
    update_stage: Callable[[str], None] | None = None,
    observe: Callable[..., None] | None = None,
    provider: dict[str, Any] | None = None,
):
    if not intent.goal.strip():
        raise HTTPException(422, "请选择一个方向或说说想学什么")
    if not cs.is_valid_slug(slug):
        raise HTTPException(422, "slug 格式非法：只允许小写字母、数字，用连字符分隔")
    if cs.subject_dir(slug).exists():
        raise HTTPException(409, f"slug 已存在：{slug}")
    provider = provider if provider is not None else require_provider()
    starting_point, needs_install, diagnostic = learner_entry(intent)
    fixture = "course_plan_setup" if needs_install else "course_plan_diagnostic" if diagnostic else "course_plan"
    if intent.web_search and update_stage:
        update_stage("搜索课程参考资料")
    research = await course_research.find(intent.goal, enabled=intent.web_search)
    research.device = system_information()
    if check_cancel:
        check_cancel()
    if update_stage:
        update_stage("规划课程路线")
    prompt = "\n".join([
        "【本课任务】根据学习资料一次交回课程简介和短课大纲。data 只含 nodes/edges，简介放在 report.brief。",
        "本轮 files 留空，report 仅写 brief。大纲只写打通目标所需的内容；没有指定课时数时，短课通常安排 4–8 节。"
        "资源和概念等可选字段按需给出，详解、长代码与题目留到产课阶段。",
        'report.brief = {"name": "20字以内的自然课程名", "purpose": "可观察的实践任务及验收标准", '
        '"environment": {"tool": "贯穿全课的具体工具及其用途", "compatibility": "适用平台、版本或标准及依据", '
        '"verification": "学习者检查环境可用的方法"}}。',
        '输出结构示例（字段值按本课替换） {"files":[],"data":{"nodes":[{"id":"intro","title":"读取样本",'
        '"objective":"读出状态行","kind":"概念","status":"未开始","prerequisites":[],"problem":"给定一份样本文本",'
        '"practice":"随堂自测：指出状态行"},{"id":"final","title":"生成样本摘要","objective":"生成两行摘要","kind":"实操",'
        '"status":"未开始","prerequisites":["intro"],"problem":"给定一份未见过的样本",'
        '"practice":"独立任务：输出两行摘要；达标证据：状态与原样本一致"}],'
        '"edges":[{"from":"intro","to":"final","reason":"用状态行生成摘要"}]},'
        '"report":{"brief":{"name":"离线样本分析","purpose":"生成可复核的摘要","environment":{"tool":"本地文本编辑器",'
        '"compatibility":"支持 UTF-8","verification":"打开样本查看首行"}}}}。',
        "保留明确给出的起点、场景和时间约束。若学习方向含糊，选一个日常任务。",
        "【规划必须遵守的起点】" + starting_point,
        ("首课 problem 必须包含「起点自测」，简述一个检查学员是否具备目标技能的小任务、通过条件，以及答不出来时"
         "需要回顾的内容。首课的 objective 仍然写本课应用成果，不能只写摸底或复习。"
         if diagnostic else ""),
        "先设计一项结课挑战，再倒推必须掌握的技能。只为独立且会用到的能力设课，合并仅为拆分步骤而重复的节点。"
        "在引入后续技能的例子中自然用一次前课能力，主要概念在首次真正需要时引入。",
        "路线至少包含一节教学课与一节结课实操；只用概念、实操两种课型，按需安排其他课时。",
        "第一课让学习者尽快做出一个可核对的结果。每节课只推进一个主要能力，先跟做再独立完成一个新变式。",
        "选择学习者所在平台和应用场景可用的真实工具，遵守用户指定工具并把示例、实操和结课任务串在同一环境中。"
        "如 Windows C++ 竞赛涉及 Dev-C++，分别说明 IDE 和实际 GCC/编译选项；比赛要求以赛事公布的环境为准。"
        "缺乏依据时选一套易安装、易验证的默认环境并写明假设。无需软件的课程用真实材料和实践场景。",
        "最后一个节点须为实操，标题说明挑战内容，prerequisites 覆盖完成挑战所需的前置课；所有教学课都必须直接或间接为它服务。",
        "结课任务用到的新库、命令和验证方法要在前置课中出现。学习者指定了测试或验收行为时，把它写进可核对的结课证据。",
        "结课挑战给新的输入、场景或限制。学习者要独立产出结果并说明一个关键选择；题面不得复用讲解的输入或解法过程。",
        f"仅阶段验收和最后一个节点的 practice 写成「{PRACTICE_FORMAT}」。阶段验收仅安排在掌握多项前置技能后的实操节点。"
        "普通课时的 practice 写成「随堂自测：<可独立完成的短变式>」。每节课的 problem 写清场景和已知条件，status 一律为未开始。",
        "课型和 practice 字段以本次约定为准。",
        "【学习资料】" + intent.model_dump_json(exclude={"web_search"}),
        research.prompt_text(),
        OUTLINE_RULES,
    ])
    feedback = ""
    for attempt in range(2):
        if check_cancel:
            check_cancel()
        if observe:
            observe("outline_model_start", attempt=attempt + 1)
        try:
            envelope = await roles.dispatch_role(provider, "generate", prompt + feedback, fixture_kind=fixture, course_budget=True)
        except HTTPException:
            raise
        except ValueError:
            envelope = {}
        except ProviderError as exc:
            messages = {
                401: "模型接口拒绝了 API Key。请在模型设置中检查密钥。",
                403: "模型接口拒绝访问。请检查 API Key 权限和模型访问权限。",
                404: "模型接口找不到所选模型或地址。请检查模型 ID 和接口地址。",
                429: "模型接口暂时限流。请稍后重试。",
            }
            raise HTTPException(502, messages.get(exc.status, "模型接口暂时未能完成请求，请重试。")) from None
        except LLMDeadlineExceeded:
            raise HTTPException(504, "等待课程规划回复超时，请重试。") from None
        except EmptyModelResponse:
            if attempt == 0:
                if update_stage:
                    update_stage("模型未交付正文，改用简化规划")
                prompt = "\n".join((
                    "输出 JSON 对象。files 为空数组，data 包含 nodes 和 edges，report.brief 包含 name、purpose、environment（tool、compatibility、verification）。",
                    "每个节点只写 id、title、objective、kind、status、prerequisites、problem、practice。"
                    "从结课任务倒推必需技能，按依赖顺序安排，每课一个成果。problem 只给场景与条件，不复述目标。"
                    "第一课无前置。每条 edge 包含 from、to、reason。",
                    f"普通课时 practice 写「随堂自测：<短变式>」，最后一节实操写「{PRACTICE_FORMAT}」。初始 status 为未开始。",
                    starting_point, intent.model_dump_json(exclude={"web_search"}), research.prompt_text(),
                ))
                continue
            raise HTTPException(502, "模型两次结束时均未交付可用课程正文。可在模型设置中选择其他模型后重试。") from None
        except ProviderTransientError:
            raise HTTPException(502, "模型没有返回可用的课程规划。可重试，或在模型设置中切换模型。") from None
        except Exception:
            raise HTTPException(502, "暂时未收到模型回复，请重试。") from None

        if observe:
            observe("outline_model_end", attempt=attempt + 1)
        report = envelope.get("report")
        try:
            brief = CourseBrief.model_validate(report.get("brief") if isinstance(report, dict) else None)
            name, purpose = brief.name.strip(), brief.purpose.strip()
            if not name or not purpose:
                raise ValueError()
        except ValueError:
            problems = ["report.brief 必须提供非空的 name、purpose 和 environment（tool、compatibility、verification）。"]
            name = purpose = ""
        else:
            problems = []

        data = envelope.get("data")
        if check_cancel:
            check_cancel()
        problems += await _outline_problems(data, check_first=True)
        if not problems:
            problems = _guided_outline_problems(data["nodes"])
            if not problems:
                problems = _entry_problems(data["nodes"], needs_install, diagnostic)
        if observe:
            observe("outline_validation", attempt=attempt + 1, problem_count=len(problems),
                    node_count=len(data["nodes"]) if isinstance(data, dict) and isinstance(data.get("nodes"), list) else 0)
        if not problems:
            if check_cancel:
                check_cancel()
            research.environment = brief.environment
            research.learner_entry = starting_point
            research.python_setup = needs_install
            research.entry_diagnostic = diagnostic
            return _save_course(name, slug, purpose, data, research=research)
        if attempt == 1:
            if not name or not purpose:
                raise HTTPException(502, "AI 没有返回完整的课程计划，请重试")
            return _gate_failure(problems)
        feedback = "\n【首轮检查发现的问题】请保留原学习目标，逐项修正并交回完整课程简介和大纲。\n" + "\n".join(
            line[:300] for line in problems[:8]
        )


async def _outline_problems(data: Any, *, check_first: bool = False) -> list[str]:
    if not isinstance(data, dict) or not isinstance(data.get("nodes"), list) or not isinstance(data.get("edges"), list):
        return ["大纲派工没有交回课程 JSON（data 键）"]
    if not data["nodes"]:
        return ["AI 返回了空大纲，请重试"]
    problems = await build_svc.run_curriculum_gate(data)
    if problems:
        return [f"{p['path']}：{p.get('message', '')}" if p.get("path") else str(p.get("message") or p)
                for p in problems[:8]]
    if check_first:
        first = data["nodes"][0]
        if first.get("prerequisites") or first.get("kind") not in ("概念", "实操"):
            return ["第一课须为概念课或实操课，且无需依赖本课程的其它课时。"]
    return []


def _guided_outline_problems(nodes: list[dict]) -> list[str]:
    if len(nodes) < 2:
        return ["至少安排一节教学课和一节结课挑战。"]
    problems = []
    names = set()
    objectives = set()
    tasks = set()
    dependencies = {}
    for node in nodes:
        title = node["title"].strip()
        objective = node["objective"].strip()
        plan = checkpoint_for(node)
        practice = str(node.get("practice") or "")
        self_check = re.fullmatch(r"随堂自测[：:]\s*\S[\s\S]*", practice.strip())
        if not title or not objective or not str(node.get("problem") or "").strip() or not (plan or self_check):
            problems.append(f"{node['id']} 须有标题、场景、目标，以及指定格式的随堂自测或独立任务。")
        if title in names or objective in objectives or (plan and plan.task in tasks):
            problems.append(f"{node['id']} 的标题、目标或独立任务与前课重复，请写出本课独有的学习成果。")
        names.add(title)
        objectives.add(objective)
        if plan:
            tasks.add(plan.task)
        if node["status"] != "未开始" or node["kind"] not in ("概念", "实操"):
            problems.append(f"{node['id']} 应为概念或实操，初始状态须为未开始。")
        dependencies[node["id"]] = node["prerequisites"]

    final = nodes[-1]
    if final["kind"] != "实操" or not checkpoint_for(final):
        problems.append("最后一课须为结课实操，使用新情境验证课程总目标。")
    upstream = set()
    pending = list(final["prerequisites"])
    while pending:
        prerequisite = pending.pop()
        if prerequisite not in upstream:
            upstream.add(prerequisite)
            pending.extend(dependencies.get(prerequisite, ()))
    unused = [node["id"] for node in nodes[:-1] if node["id"] not in upstream]
    if unused:
        problems.append("这些课没有通向结课挑战，请补齐前置关系或删去支线：" + "、".join(unused))
    return problems


def _save_course(
    name: str, slug: str, purpose: str, data: dict[str, Any], *,
    research: course_research.CourseResearch | None = None,
):
    summary = cs.create_subject(name, slug, purpose, curriculum=data, research=research)
    if summary is None:
        raise HTTPException(409, f"slug 已存在：{slug}")
    return {"summary": summary, "curriculum": data}


async def generate_course(payload: GenerateCourseRequest, provider: dict[str, Any] | None = None):
    name = payload.name.strip()
    purpose = payload.purpose.strip()
    if not name or not purpose or not payload.level.strip() or not payload.background.strip():
        raise HTTPException(422, "name、purpose、level、background 均不能为空")
    if payload.slug is not None:
        if not cs.is_valid_slug(payload.slug):
            raise HTTPException(422, "slug 格式非法：只允许小写字母、数字，用连字符分隔")
        slug = payload.slug
    else:
        slug = cs.generate_slug(name)
    if cs.subject_dir(slug).exists():
        raise HTTPException(409, f"slug 已存在：{slug}")
    provider = provider or require_provider()
    try:
        envelope = await roles.dispatch_role(provider, "generate", _generate_user_prompt(payload), fixture_kind="generate")
    except HTTPException:
        raise
    except ValueError as exc:
        raise HTTPException(502, str(exc)) from None
    except Exception:
        raise HTTPException(502, "大纲生成请求失败，请检查模型连接后重试。") from None

    data = envelope.get("data")
    problems = await _outline_problems(data)
    if problems:
        if not isinstance(data, dict) or not data.get("nodes") or not isinstance(data.get("edges"), list):
            raise HTTPException(502, problems[0])
        return _gate_failure(problems)
    return _save_course(name, slug, purpose, data, research=course_research.CourseResearch(device=system_information()))
