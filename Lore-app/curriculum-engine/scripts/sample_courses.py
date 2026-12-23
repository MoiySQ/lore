"""Opt-in isolated LCE sample generation. Does not write to desktop data."""
from __future__ import annotations

import argparse
import ast
import io
import json
import re
import tokenize
from pathlib import Path
import sys

from cost_ledger import CostLedger
from real_model import QWEN, LEDGER, MODEL, load_provider, paid_json

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from lore_curriculum import design, evaluate
from lore_curriculum.binding import AssessmentDraft, bind_assessment
from lore_curriculum.workspace import project_errors, project_snapshot, render_workspace, python_blocks


class ReviewValidationError(ValueError):
    """The reviewer returned JSON, but it did not satisfy the review schema."""

    category = "review_content"


def list_value(value, *, split=False):
    """Normalize model scalar/list drift before validating the engine request."""
    if value is None:
        return []
    if isinstance(value, list):
        return [item for item in value if isinstance(item, (str, int)) and str(item).strip()]
    if isinstance(value, str):
        if split:
            return [item.strip() for item in re.split(r"[,，;；、\n]+", value) if item.strip()]
        return [value.strip()] if value.strip() else []
    return [value]


SUBJECTS = {
    "python": (24, "Windows，已装Python 3，只听过变量。用标准库从零制作名叫webtool的本地文本工具。"
               "第1课用资源管理器创建webtool文件夹、显示扩展名、地址栏打开PowerShell、记事本保存main.py、"
               "运行和改写一行print，解释终端及工作目录。第2课手建data.txt读取本地文本，第3课按不同输入输出可读结果。"
               "逐渐学会统计并跳过坏行、生成报告、定位错误、用陌生文件独立复核。全程不联网，不涉及包、第三方库或命令行参数。"),
    "math": (30, "初中函数建模，会四则运算、解简单方程和坐标，纸笔学习。从表格、对应关系、一次函数、"
             "读图和参数逐步过渡到二次函数和建模。独立根据陌生数据比较方案、计算和检验误差、说明适用范围并提交决策报告。"),
    "english": (3, "能读简单英文句子，用纸笔阅读英语技术文档。从识别术语和动作，过渡到条件、禁止和例外，"
                "最后独立把一段陌生英语说明写成准确可执行的中文指南，逐条引用原文核对。"),
}

TEACHING_RULES = {
    "python": (
        "第一课只需完成一行可运行的print，明确 Windows 文件资源管理器、PowerShell、工作目录、"
        "记事本另存为所有文件、python main.py与预期输出。第二课必须提供data.txt的完整内容、UTF-8保存、"
        "读取代码与结果。第二课只使用普通的非空、无制表符文本，不要求学员制作或判断空行、空格行、制表符或坏行。"
        "这些输入要等到真正教授坏行规则的后续课程再首次作为练习和验收材料出现。第三课更换文件内容并比较输出。"
        "第一课运行前必须显示并确认 PowerShell 当前路径以 webtool 结尾，并解释当前路径就是工作目录。"
        "第一课已经进入 webtool 文件夹后，记事本“另存为”的文件名只能写 main.py；"
        "不得写 webtool\\main.py，否则会造成 webtool\\webtool\\main.py 的路径歧义。"
        "首次遇到每个代码结构时先解释它。"
        "每课给出完整可运行代码和输入内容，不能引用尚未创建的文件；保持代码演进的一致性。"
        "严格按课程计划首次引入代码结构，后课不得提前使用with、continue、函数、异常、enumerate、"
        "列表方法、join、splitlines、max、sorted或字典统计。术语在正文首次出现的同课terms中定义。"
        "坏行判断必须保留原始line来检查制表符，例如if '\\t' in line or not line.strip()，"
        "禁止在strip后的s上检查制表符。示范、跟练和练习的输出只能写经过核对的一个正确结果，"
        "不得保留自我纠错过程。"
    ),
    "math": (
        "题目给出全部数据和单位，先从具体表、图和直观变化出发再引入符号。"
        "每个公式先说明含义并示范计算；验收答案逐步计算、回代和解释适用范围。"
        "避免突然引入未学的代数求根、拟合、误差定义。"
    ),
    "english": (
        "使用完整、自然且操作逻辑合理的自拟文档。首课给出明确、有限的技术词汇表，"
        "区分用户需执行的动作（如Open the file）与系统的状态或响应（如The warning appears）。"
        "不用统计所有动词或术语数量作为评价，不要求学员猜测什么词算术语。"
        "二课条件写为如果条件成立就执行指定动作，禁止用must not或do not，例外用except，"
        "unless条件可选；每个例子先核对语义。第三课新文档须包含明确的动作、条件、禁止、例外，"
        "逐条完整翻译，引用真实自拟原句，保留每一个限制和指代。独立练习不泄露答案。"
    ),
}

PAIRED_RULES = {
    "python": (
        "先双击进入webtool，另存为时再次确认位置与文件名，区别终端命令和文件代码。"
        "首次读取先解释把结果存入名字的等号、指定编码的选项和关闭文件。"
        "第三课只换输入，先预测再观察，不引入循环、格式化字符串或统计。"
        "明确坏行是内容不合约定的行，不能把忽略解码错误当作跳过坏行。不要覆盖读者个人文件。"
        "讲解制表符判断时必须准确说明：strip()只去掉字符串开头和结尾的空白，"
        "包括首尾制表符，但不会去掉行中间的制表符；因此必须在原始line上检查'\\t'，"
        "不能说strip()会去掉所有制表符，也不能把line.strip()上的制表符检查说成完全正确。"
    ),
    "math": (
        "新公式逐个定义字母、单位与取值范围。独立题提供不同数据并给出完整核对。"
        "不要假设学过配方、因式分解或根式，必要时先用小整数表试算。区分离散和连续取值。"
    ),
    "english": (
        "全课只用同一款虚构的简易笔记应用，先给出全部新词中文含义。"
        "只用If表条件，Do not表禁止，except表例外，禁止使用unless和多层条件。"
        "跟练、独立题和示范用不同句子。末课独立题提供全部英文原文，答案逐句原文对照。"
    ),
}

# These values are part of the lesson contract, not typographical preferences.
# A generated lesson may explain them in different words, but it must preserve
# the concrete command, file name, input and output that the reverse plan chose.
PLANNED_CONTRACT_RULE = (
    "planned 是不可改写的教学接口。逐字段核对当前课的 demo、practice、evidence、recover 和 requires；"
    "objective、prior 由课件依据 planned 和已学内容准确概括，不得超出 planned 的实际操作。"
    "保留其中指定的文件名、命令、数据、输出、行数、顺序和练习条件。"
    "不得用更简单或更复杂的自选数据替换 planned.practice，也不得把跟练内容当成独立练习。"
    "如果 planned 给出具体字符串、数字、文件名或命令，原样保留后再补充白话解释。"
)


def cross_reviewer(model):
    if model not in (MODEL, QWEN):
        raise ValueError("unsupported author")
    return QWEN if model == MODEL else MODEL


CROSS_RULES = {
    "python": (
        "webtool是我们为本地文本统计工具取的名字，先说明它解决什么、现在还不存在。"
        "首课用Win+R输入notepad启动记事本，再另存为main.py，不要双击.py编辑。"
        "示范与练习说明在哪个窗口、哪个目录输入什么，用哪条命令运行，如何看懂结果。"
        "第二课明确文件末尾是否按回车。以文本模式读取时默认将CRLF转成一个换行符。"
        "只用已经教过的代码或当场用白话分解新写法，勿把完整示范重复粘贴到跟练。"
        "每课terms必须收录正文实际使用的新术语：若正文出现“变量、赋值、缩进、条件、循环、函数、列表、字典”之一"
        "（包括“行号变量”“计数器变量”这类复合词），而前课terms尚未定义，必须在本课terms新增该标准词的完整条目，"
        "不能只在正文或标题里口头带过。"
    ),
    "english": (
        "每次引入新词在原句旁给中文词义。if只在句首，except只用于肯定的批量动作，"
        "如归档一组笔记时排除其中一条。禁止和例外分句，不能把未禁止推成授权。"
        "示范、跟练、各课独立练习不得复用任何完整英文句子。第三课换新材料，"
        "答案逐句写英文原句、准确译文及动作的范围，不额外推断动作或顺序。"
    ),
    "math": (
        "每课先算完所有样例、练习并逐点核对再输出。表格、图、公式、答案统一单位和范围。"
        "必要的图给出可直接照画的刻度、坐标和连线方式；区分格线与格间位置。"
        "说明为什么选这个模型，避免仅换数字重复同一课。"
    ),
}


PYTHON_ASSESSMENT_CONTRACT = (
    "本课程的结课工作区契约已经固定，不能自行改名或增加目录。输入文件必须叫 data.txt，"
    "它与 main.py 位于 webtool 根目录。输出文件必须叫 report.txt，也位于 webtool 根目录，"
    "不得使用 output/、子目录、input.log、records.txt 或任何 .log 文件。"
    "学员先创建并运行 main.py 的初始版本，然后手动创建 data.txt，程序最后覆盖写入根目录 report.txt。"
    "结课复核时不修改 main.py 的代码，先把另一份同样位于根目录的 .txt 文件临时改名为 data.txt，"
    "运行后再恢复文件名，以此替换输入。"
    "但课程示范统一使用 data.txt。输入验收动作中的空白行和制表符材料必须绑定到真正讲授坏行规则的后续课程，"
    "不得要求第二课在尚未解释这些字符前制作或判断它们。验收动作要分别绑定到真正教会该动作的课程，"
    "不能把创建、编程、运行、查看报告和最终复核全部塞到最后一课。"
)

# These IDs are a cross-stage interface.  The assessment author, reverse
# planner, lesson binder and course validator must all refer to the same
# observable actions.  Keeping this list in one place prevents correction
# calls from silently renaming an action and breaking the outline contract.
PYTHON_ASSESSMENT_KEYS = (
    "workspace",
    "initialrun",
    "readinput",
    "badlines",
    "report",
    "independent",
    "final",
)

# Each fixed check is bound to one specific lesson slot.  Describe the
# observable action at that slot's actual teaching stage; otherwise the model
# writes report.txt requirements into early reading lessons and the outline
# reviewer correctly rejects the binding as impossible.
PYTHON_ASSESSMENT_OBSERVABLES = (
    "\n七个固定验收动作必须与下列教学节点和可观察结果一致，不得提前要求尚未教授的文件或报告："
    "workspace（第1课）：在 webtool 根目录打开 PowerShell，确认当前路径以 webtool 结尾并保存 main.py；"
    "initialrun（第1课）：运行 main.py，终端显示初始 print 的文本（此时不要求 data.txt 或 report.txt）；"
    "readinput（第2课）：手动创建普通文本 data.txt 并运行 main.py，终端显示读取到的完整文本"
    "（允许 print 在末尾多出一个空行，不要求 report.txt，也不判断坏行）；"
    "badlines（第6课）：在含空白行和任意位置制表符的输入上运行程序，终端准确指出这些坏行、不误判正常行"
    "（不要求 report.txt）；"
    "report（第11课）：运行后根目录生成 report.txt，内容包含有效行数和全部坏行行号；"
    "independent（第18课）：不修改 main.py，把陌生 .txt 临时改名为 data.txt 运行，"
    "report.txt 反映新输入的有效行数与坏行行号，随后恢复原文件名；"
    "final（第24课）：提交最终 report.txt，核对有效行数、全部坏行行号，以及空白行或任意位置含制表符均为坏行。"
)


def assessment_contract_errors(spec, subject):
    """Reject model-invented resources before they contaminate the outline."""
    if subject != "python":
        return []
    text_blob = json.dumps(spec, ensure_ascii=False).casefold()
    task_blob = str(spec.get("task", "")).casefold()
    errors = []
    if "data.txt" not in task_blob:
        errors.append("Python结课契约必须使用 data.txt 作为课程示范输入")
    if "report.txt" not in task_blob:
        errors.append("Python结课契约必须使用根目录 report.txt 作为输出")
    for forbidden in ("input.log", "records.txt", "output/report.txt", "output\\report.txt", ".log"):
        if forbidden in task_blob:
            errors.append(f"Python结课契约不能出现 {forbidden}，工作区文件名必须统一")
    checks = spec.get("checks")
    if not isinstance(checks, list):
        errors.append("Python assessment 必须提供 checks 数组")
        return errors
    actual_keys = [item.get("key") for item in checks if isinstance(item, dict)]
    if actual_keys != list(PYTHON_ASSESSMENT_KEYS):
        errors.append(
            "[assessment-key-contract] Python assessment checks 的 key 必须严格按固定顺序使用："
            + "、".join(PYTHON_ASSESSMENT_KEYS)
            + f"，实际为：{actual_keys!r}"
        )
    if len(checks) != len(PYTHON_ASSESSMENT_KEYS):
        errors.append(
            f"[assessment-key-contract] Python assessment 必须包含 {len(PYTHON_ASSESSMENT_KEYS)} 个固定验收动作"
        )
    if checks and sum(bool(item.get("final")) for item in checks if isinstance(item, dict)) != 1:
        errors.append("[assessment-key-contract] Python assessment 只能有一个 final=true 的验收动作")
    elif checks and not bool(checks[-1].get("final")):
        errors.append("[assessment-key-contract] Python assessment 的 final=true 必须是最后一个固定验收动作")
    return errors


def normalize_python_assessment(spec):
    """Remove ambiguous operational wording from the model's assessment draft."""
    if not isinstance(spec, dict):
        return spec
    task = str(spec.get("task", ""))
    task = task.replace("把该文件作为输入运行程序", "先将该文件临时改名为 data.txt，且不修改 main.py，再运行程序")
    task = task.replace("逐行记录坏行行号", "列出所有坏行行号")
    spec["task"] = task
    failure = str(spec.get("failure", ""))
    failure = failure.replace("未先运行再创建 data.txt", "未先创建并运行 main.py 的初始版本")
    spec["failure"] = failure
    return spec


def assessment(prompt, folder, subject, provider):
    """Generate and validate the final assessment before reverse planning."""
    revision = prompt
    for attempt in range(3):
        name = "assessment" if not attempt else f"assessment-correction-{attempt}"
        spec = query(folder, name, revision, provider, 2400)
        if subject == "python":
            spec = normalize_python_assessment(spec)
        errors = assessment_contract_errors(spec, subject)
        try:
            spec = AssessmentDraft.model_validate(spec).model_dump()
        except (TypeError, ValueError) as exc:
            errors.append(str(exc))
        if not errors:
            return spec
        save(folder / f"{name}-defects.json", errors)
        revision = prompt + "\n上一个结课验收不符合固定契约。请完整重写JSON并逐项修复：\n" + json.dumps(
            errors, ensure_ascii=False
        )
    raise ValueError(errors)


def rules(subject, cross):
    base = TEACHING_RULES[subject]
    if cross and subject == "english":
        base = base.replace("unless条件可选；", "")
    return base + ("\n" + CROSS_RULES[subject] if cross else "")


def directory(root, model, subject, run):
    if model not in (MODEL, QWEN):
        raise ValueError("unknown model")
    return root / model / subject / str(run)


def save(path, value):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def read(path):
    return json.loads(path.read_text(encoding="utf-8"))


WORKSPACE_PREFIX = re.compile(r"webtool[\\/]+(?=[A-Za-z0-9_\-]+\.[A-Za-z0-9]+)")


def normalize_plan(plan):
    """Strip the webtool prefix from planned file names in a compiled plan.

    The first Python lesson has already entered the webtool folder, so the
    save-as name is ``main.py``, never ``webtool\\main.py``.  Older outlines
    keep the prefix in their planned demo, which makes an independent reviewer
    flag the corrected lesson as contradicting ``planned``.  Normalizing at
    compile time keeps the plan, generator, reviewer and workspace renderer on
    the same operational contract.
    """
    cleaned = plan.model_copy(deep=True)

    def clean(value):
        return WORKSPACE_PREFIX.sub("", value)

    for capability in cleaned.request.capabilities:
        for field in ("title", "demo", "practice", "evidence", "recover", "why",
                      "recall", "milestone", "environment"):
            value = getattr(capability, field)
            if isinstance(value, str):
                setattr(capability, field, clean(value))
        for field in ("uses", "creates", "terminology", "needs", "requires",
                      "covers", "introduces"):
            value = getattr(capability, field)
            if isinstance(value, list):
                setattr(capability, field, [clean(item) for item in value])
    for lesson in cleaned.lessons:
        for field in ("expected", "recovery", "checkpoint"):
            value = getattr(lesson, field)
            if isinstance(value, str):
                setattr(lesson, field, clean(value))
    return cleaned


def reuse_plan(folder, model, subject):
    from lore_curriculum.schemas import CurriculumPlan
    if (folder.parent.name != subject or folder.parent.parent.name != model
            or not (folder / "outline.json").is_file()
            or read(folder / "outline.json")["meta"]["model"] != model):
        raise ValueError("大纲来源与指定模型或学科不符")
    plan = CurriculumPlan.model_validate(read(folder / "plan.json"))
    if ((len(plan.lessons), plan.request.goal) != SUBJECTS[subject] or not evaluate(plan).passed
            or not plan.request.assessment.steps or not plan.request.assessment.requirements
            or not (folder / "assessment.json").is_file() or not (folder / "approved-outline.json").is_file()):
        raise ValueError("大纲未通过当前版本校验")
    approval = read(folder / "approved-outline.json")
    if approval["reviewer"] != cross_reviewer(model) or approval["author"] != model:
        raise ValueError("大纲缺少交叉审核")
    review = validate_review(approval["review"])
    normalized = normalize_plan(plan)
    if (review["score"] < 85 or any(f["severity"] == "blocking" for f in review["findings"])
            or compile_outline(approval["outline"], subject) != normalized):
        raise ValueError("大纲与审核内容不一致")
    return normalized


def text(value):
    items = value if isinstance(value, list) else [value]
    if not items or not all(isinstance(x, str) and x.strip() for x in items):
        raise ValueError("expected nonempty text or a list of nonempty strings")
    return "；".join(items)


def early_gaps(rows):
    checks = [("webtool", "powershell", r"main\.py", "print"), (r"data\.txt", "读|read"),
              ("输入|更换|换成|修改文件|改变内容|不同内容", "输出|打印|显示|结果")]
    return [i for i, (row, terms) in enumerate(zip(rows, checks), 1)
            if any(not re.search(term, json.dumps(row, ensure_ascii=False), re.I) for term in terms)]


def outline_errors(rows, subject):
    count = SUBJECTS[subject][0]
    if not isinstance(rows, list) or len(rows) != count:
        return [f"必须完整输出{count}课，不可缺课或加课"]
    errors = []
    for i, row in enumerate(rows, 1):
        if not isinstance(row, dict) or row.get("n") != i:
            errors.append(f"第{i}课编号错误")
        elif not isinstance(row.get("requires"), list) or any(
            type(p) is not int or not 1 <= p < i for p in row["requires"]
        ):
            errors.append(f"第{i}课前置必须是更早的课号")
    if subject == "python" and early_gaps(rows):
        errors.append("前三课需依次完成创建并运行、读取本地文本、换输入比较输出")
    if subject == "python":
        errors.extend(python_core_outline_errors(rows))
    return errors


# These structures are useful in other Python courses, but they are not part
# of the fixed webtool deliverable.  Keeping them in the generic structure
# catalogue made a fixed-length outline treat optional refactors as mandatory
# milestones.  The boundary check belongs here, before the outline becomes an
# LCE capability graph, so downstream lesson generation cannot inherit the
# inflated scope.
PYTHON_WEBTOOL_OPTIONAL_STRUCTURES = {
    "splitlines",
    "max",
    "sorted",
    "字典 get",
}

PYTHON_WEBTOOL_CORE_STRUCTURES = (
    "for 循环",
    "if 条件",
    "else 分支",
    "with 文件上下文",
    "continue",
    "函数定义",
    "try/except",
    "enumerate",
    "列表 append",
    "join",
)

PYTHON_WEBTOOL_LESSON_SLOTS = (
    "1建目录、显示扩展名、打开PowerShell、保存并运行main.py",
    "2手动创建普通文本data.txt并读取完整文本，统一说明UTF-8保存",
    "3只更换data.txt并预测、核对输出变化",
    "4按行读取并显示",
    "5识别空白行",
    "6在原始line上识别空白行和制表符坏行，并完成坏行输入验收",
    "7统计有效行数",
    "8记录坏行行号",
    "9用列表收集坏行行号",
    "10用join格式化坏行行号",
    "11生成根目录report.txt",
    "12用with改写读写并核对结果",
    "13用continue跳过坏行并保持结果",
    "14用函数封装坏行判断",
    "15处理缺少data.txt并恢复",
    "16用enumerate取得从1开始的行号",
    "17整合为一份稳定可运行的程序",
    "18将陌生小文件临时改名为data.txt核对报告，不修改main.py",
    "19用更长且包含多类坏行的输入练习",
    "20不改核心逻辑完成一次完整交付演练",
    "21练习无坏行和全是坏行的边界输入",
    "22根据错误输出定位并恢复程序",
    "23按结课清单逐项自检工作区",
    "24将陌生根目录文件临时改名为data.txt完成最终独立复核，不修改main.py",
)


def python_core_outline_errors(rows):
    """Reject scope inflation in the webtool course at the outline boundary."""
    errors = []
    errors.extend(python_outline_data_errors(rows))
    # ``read()`` returns the file's final newline and ``print(text)`` adds
    # another one.  A draft that honestly records this extra blank line is
    # correct, not a contradiction, and the trailing blank line is not the
    # blank-line *validation* that lesson 2 must not teach yet.
    trailing_blank = re.compile(
        r"(?:末尾|输出|结果|屏幕|终端|最后)[^。；\n]{0,18}(?:多|增加|加|产生|出现|保留)[^。；\n]{0,12}(?:空行|换行)"
        r"|(?:多|增加|加|产生|出现|保留)(?:出|了)?[^。；\n]{0,8}(?:空行|换行)"
        r"|额外的?[^。；\n]{0,8}(?:空行|换行)"
        r"|(?:print|输出|显示)[^。；\n]{0,16}(?:多|增加|加|产生|出现|保留)[^。；\n]{0,12}(?:空行|换行)"
    )
    for row in rows:
        if not isinstance(row, dict):
            continue
        number = row.get("n", "?")
        introduced = row.get("introduces") or []
        if not isinstance(introduced, list):
            continue
        forbidden = sorted(set(introduced) & PYTHON_WEBTOOL_OPTIONAL_STRUCTURES)
        if forbidden:
            errors.append(
                f"第{number}课把结课任务不需要的结构列为必修：{forbidden}。"
                "请改为练习、迁移或调试，不要增加新的主线概念"
            )

        # Scan the actual instructional claims, while excluding a sentence
        # that merely says a feature is not being introduced.
        # Recovery text may legitimately name a feature while explaining an
        # old mistake.  Scope checks therefore inspect only positive lesson
        # content and leave recovery guidance to the material validator.
        body = "\n".join(str(row.get(key, "")) for key in
                         ("title", "demo", "practice", "evidence"))
        active = _instructional_text(body)
        if re.search(r"\bsorted\s*\(", active, re.I):
            errors.append(f"第{number}课使用 sorted()，逐行读取已天然保证行号升序")
        if re.search(r"(?:\.splitlines\s*\(|\bsplitlines\b)", active, re.I):
            errors.append(f"第{number}课使用 splitlines()，与现有逐行读取重复")
        if re.search(r"\bmax\s*\(", active, re.I):
            errors.append(f"第{number}课使用 max()，结课报告不要求最大坏行号")
        if re.search(r"\.get\s*\(\s*[^,]+,\s*0\s*\)", active, re.I):
            errors.append(f"第{number}课使用字典 get 统计，结课报告不要求坏行类型统计")
        if re.search(r"坏行(?:类型|种类)(?:统计|计数)|统计坏行类型", active, re.I):
            errors.append(f"第{number}课增加结课契约之外的坏行类型统计")
        if str(number) in {"18", "24"} and re.search(
                r"(?:改|修改|更改)\s*main\.py.{0,40}(?:data\.txt|check\.txt|输入)", active, re.I):
            errors.append(f"第{number}课必须通过临时重命名输入文件完成复核，不得修改 main.py")
        if str(number) == "1":
            if not re.search(r"(?:地址栏|PowerShell).{0,80}(?:路径|工作目录|确认|显示)", body, re.I):
                errors.append("第1课必须明确确认PowerShell当前路径以 webtool 结尾，并解释它就是工作目录")
        scope_active = trailing_blank.sub("", active)
        if str(number) == "2" and re.search(r"(?:空行|制表符|\\t|Tab|坏行)", scope_active, re.I):
            errors.append("第2课只负责创建并读取普通文本，空行和制表符应在后续坏行课程首次出现")
        if str(number) == "1" and re.search(
                r"另存为\s*[`'\"]?webtool[\\/]+main\.py",
                body,
                re.I,
        ):
            errors.append(
                "第1课已进入webtool文件夹，另存为文件名必须写main.py，不能写webtool\\main.py"
            )
        # A common outline contradiction is reading a file with ``read`` and
        # then calling ``print(text)`` after requiring a trailing newline.
        # The print call adds another newline, so a claim of exactly N visible
        # lines is false. Catch it before lesson generation creates a workspace
        # whose observed stdout can never match the planned demo.
        if (re.search(r"\b(?:text|content)\s*=\s*\w+\.read\s*\(\s*\)", body, re.I)
                and re.search(r"\bprint\s*\(\s*(?:text|content)\s*\)", body, re.I)
                and re.search(r"(?:末尾|最后一行).{0,12}(?:回车|换行)", body)
                and re.search(r"(?:输出|显示).{0,8}(?:仅)?两行", body)
                and not trailing_blank.search(body)):
            errors.append(
                f"第{number}课的示范输出与文件末尾换行矛盾：read()+print(text)会多出一个换行"
            )
    return errors


_CN_DIGITS = {"一": 1, "二": 2, "两": 2, "三": 3, "四": 4, "五": 5,
              "六": 6, "七": 7, "八": 8, "九": 9, "十": 10}


def _outline_number(value):
    if str(value).isdigit():
        return int(value)
    return _CN_DIGITS.get(str(value))


def _outline_declared_rows(segment):
    """Parse an enumerated ``data.txt`` exercise into its concrete lines."""
    head = segment.split("。")[-1]
    match = re.search(
        r"(?:含|改为|仅|有)\s*([0-9一二两三四五六七八九十]+)\s*行[^：:，。]*[：:]\s*([^，。]+)",
        head,
    )
    count = None
    if match:
        count = _outline_number(match.group(1))
        content = match.group(2)
    else:
        match = re.search(
            r"([0-9一二两三四五六七八九十]+)\s*行(?:正常文本|普通文本|文本)\s*([^，。]+)",
            head,
        )
        if match:
            count = _outline_number(match.group(1))
            content = match.group(2)
        else:
            match = re.search(r"(?:再改为|改为)\s*([^，。]+)", head)
            if not match:
                return None
            content = match.group(1)
            if "行" in content and "：" in content:
                return None
    # A leading tab is data (``\t五`` is a bad row), so only trim spaces and
    # backticks; str.strip() would silently erase the tab and mask the error.
    items = [part.strip(" `\u3000") for part in content.split("、") if part.strip(" `\u3000")]
    if not items:
        return None
    return count, items


def python_outline_data_errors(rows):
    """Check that enumerated webtool data matches its own valid/bad-row counts.

    An internally contradictory planned exercise cannot be satisfied by any
    lesson: following the planned data breaks the expected count, while
    changing the data breaks the planned input. Reviewers otherwise burn every
    repair round on the same impossible requirement, so catch the arithmetic
    at the outline boundary before lessons are generated.
    """
    errors = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        number = row.get("n", "?")
        for field in ("demo", "practice"):
            text = str(row.get(field, ""))
            if "data.txt" not in text or "有效行数" not in text:
                continue
            parts = text.split("运行核对")
            for index in range(1, len(parts)):
                previous = parts[index - 1].split("。")[-1]
                if not re.search(r"(?:data\.txt|改为|含|仅)", previous):
                    continue
                parsed = _outline_declared_rows(previous)
                if not parsed:
                    continue
                declared_count, items = parsed
                tail = parts[index].split("。")[0]
                expected_match = re.search(r"有效行数\s*[：:]?\s*(\d+)", tail)
                if not expected_match:
                    continue
                expected_valid = int(expected_match.group(1))
                bad_rows = [
                    position for position, item in enumerate(items, 1)
                    if "空行" in item or "空白行" in item or "\t" in item or "\\t" in item
                ]
                actual_valid = len(items) - len(bad_rows)
                bad_match = re.search(r"坏行行号\s*[：:]?\s*([0-9,，、\s]+|为空|无|没有)", tail)
                expected_bad = []
                if bad_match:
                    value = bad_match.group(1).strip()
                    if value not in {"为空", "无", "没有"}:
                        expected_bad = [int(item) for item in re.findall(r"\d+", value)]
                problems = []
                if declared_count is not None and declared_count != len(items):
                    problems.append(f"声明共{declared_count}行，实际列出{len(items)}行")
                if actual_valid != expected_valid:
                    problems.append(f"应有{actual_valid}行有效，却写有效行数{expected_valid}")
                if expected_bad and expected_bad != bad_rows:
                    problems.append(f"坏行行号应写{bad_rows}，却写{expected_bad}")
                if problems:
                    errors.append(
                        f"第{number}课 {field} 的 data.txt 数据与预期自相矛盾（{'；'.join(problems)}）。"
                        "请修正数据或预期，保证按行所列输入逐行判断后结果一致"
                    )
    return errors


def outline_contract_errors(raw):
    """Validate the machine contract before handing an outline to LCE."""
    errors = []
    requirements = raw.get("assessment_requirements")
    steps = raw.get("assessment_steps")
    rows = raw.get("lessons")
    if not isinstance(requirements, list) or not requirements or not isinstance(steps, list) or not steps:
        return ["必须提供 assessment_requirements 和 assessment_steps 数组"]
    requirement_ids = set()
    for item in requirements:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) and item[key].strip()
            for key in ("id", "action", "evidence")
        ):
            errors.append("每个 assessment_requirements 项必须含非空 id、action、evidence")
            continue
        if item["id"] in requirement_ids:
            errors.append(f"验收要求 ID 重复：{item['id']}")
        requirement_ids.add(item["id"])
        for key in ("prerequisites", "resources", "terms"):
            if not isinstance(item.get(key, []), list):
                errors.append(f"验收要求 {item['id']} 的 {key} 必须是数组")
        if list_value(item.get("resources")):
            errors.append(f"验收要求 {item['id']} 的 resources 在资源声明前必须为空数组")
        if list_value(item.get("terms"), split=True):
            errors.append(f"验收要求 {item['id']} 的 terms 在术语声明前必须为空数组")
        for capability in list_value(item.get("prerequisites"), split=True):
            if str(capability).startswith("requirement."):
                errors.append(f"验收要求 {item['id']} 的 prerequisites 必须是能力ID，不能是 {capability}")
        for term in list_value(item.get("terms"), split=True):
            if str(term).startswith("cap."):
                errors.append(f"验收要求 {item['id']} 的 terms 不能使用能力ID {term}")
    capability_ids = {f"cap.{row.get('n')}" for row in rows or [] if isinstance(row, dict)}
    final_capabilities = raw.get("final_capabilities", [])
    by_id = {f"cap.{r['n']}": r for r in rows or [] if isinstance(r, dict) and "n" in r}
    if not isinstance(final_capabilities, list) or not final_capabilities or not all(
            isinstance(key, str) for key in final_capabilities):
        errors.append("final_capabilities 必须是能力ID数组")
    else:
        unknown_final = set(list_value(final_capabilities, split=True)) - capability_ids
        if unknown_final:
            errors.append(f"final_capabilities 引用了未知能力：{sorted(unknown_final)}")
        pending = list(final_capabilities)
        reached = set()
        while pending:
            key = pending.pop()
            if key not in reached and key in by_id:
                reached.add(key)
                pending.extend(f"cap.{p}" for p in list_value(by_id[key].get("requires")))
        if capability_ids - reached:
            errors.append(f"以下课不支持最终目标，请按真实需要重新设计：{sorted(capability_ids - reached)}")
    for item in requirements:
        if not isinstance(item, dict):
            continue
        for capability in list_value(item.get("prerequisites"), split=True):
            if str(capability) not in capability_ids:
                errors.append(f"验收要求 {item.get('id')} 引用了未知前置能力 {capability}")
    for row in rows or []:
        if isinstance(row, dict):
            unknown = set(list_value(row.get("covers"), split=True)) - requirement_ids
            if unknown:
                errors.append(f"{row.get('n')} 课 covers 引用了不存在的验收要求：{sorted(unknown)}")
            invalid = {
                str(value) for value in list_value(row.get("covers"), split=True)
                if not str(value).startswith("requirement.")
            }
            if invalid:
                errors.append(f"{row.get('n')} 课 covers 必须全部是验收要求ID：{sorted(invalid)}")
    previous = set()
    covered_by_steps = set()
    step_capabilities = {
        str(item.get("capability"))
        for item in steps
        if isinstance(item, dict) and isinstance(item.get("capability"), str)
    }

    def assessed_prerequisites(capability):
        """Return transitive prerequisites that also have an assessment owner."""
        seen = set()
        pending = [capability]
        while pending:
            current = pending.pop()
            row = by_id.get(current, {})
            for prerequisite in list_value(row.get("requires"), split=True):
                prerequisite_id = f"cap.{prerequisite}" if str(prerequisite).isdigit() else str(prerequisite)
                if prerequisite_id not in seen:
                    seen.add(prerequisite_id)
                    pending.append(prerequisite_id)
        return seen & step_capabilities

    for item in steps:
        if not isinstance(item, dict) or not all(
            isinstance(item.get(key), str) and item[key].strip()
            for key in ("id", "action", "evidence", "capability")
        ):
            errors.append("每个 assessment_steps 项必须含非空 id、action、evidence、capability")
            continue
        if item["capability"] not in capability_ids:
            errors.append(f"验收步骤 {item['id']} 引用了未知能力 {item['capability']}")
        covered_by_steps.update(list_value(item.get("covers"), split=True))
        if not isinstance(item.get("prerequisites", []), list):
            errors.append(f"验收步骤 {item['id']} 的 prerequisites 必须是数组")
        elif any(str(value).startswith("requirement.") for value in item.get("prerequisites", [])):
            errors.append(f"验收步骤 {item['id']} 的 prerequisites 必须是能力ID，不能包含验收要求ID")
        elif not set(item.get("prerequisites", [])).issubset(previous):
            errors.append(f"验收步骤 {item['id']} 的前置能力没有在更早步骤完成")
        capability = item.get("capability")
        blocked = assessed_prerequisites(capability) - previous if isinstance(capability, str) else set()
        if blocked:
            errors.append(
                f"验收步骤 {item['id']} 在前置能力完成前绑定 {capability}，"
                f"请把它移到这些能力之后：{sorted(blocked)}"
            )
        for key in ("resources", "terms"):
            if not isinstance(item.get(key, []), list):
                errors.append(f"验收步骤 {item['id']} 的 {key} 必须是数组")
        if list_value(item.get("resources")):
            errors.append(f"验收步骤 {item['id']} 的 resources 在资源声明前必须为空数组")
        if list_value(item.get("terms"), split=True):
            errors.append(f"验收步骤 {item['id']} 的 terms 在术语声明前必须为空数组")
        for term in list_value(item.get("terms"), split=True):
            if str(term).startswith("cap."):
                errors.append(f"验收步骤 {item['id']} 的 terms 不能使用能力ID {term}")
        for resource in list_value(item.get("resources"), split=True):
            if str(resource).startswith("cap.") or str(resource).startswith("requirement."):
                errors.append(f"验收步骤 {item['id']} 的 resources 不能使用结构ID {resource}")
        previous.add(item.get("capability"))
        covers = list_value(item.get("covers"), split=True)
        lesson = by_id.get(item["capability"], {})
        if "covers" in lesson and not set(covers).issubset(list_value(lesson["covers"])):
            errors.append(f"{item['id']} 指向的 {item['capability']} 没有教授对应要求 {covers}")
        if covers and any(str(value) not in requirement_ids for value in covers):
            errors.append(f"验收步骤 {item['id']} 的 covers 引用了不存在的验收要求")
        covered_by_steps.update(covers)
    if steps and not covered_by_steps:
        errors.append("assessment_steps 必须通过 covers 明确覆盖验收要求")
    elif steps and covered_by_steps != requirement_ids:
        errors.append(
            "assessment_steps 未覆盖全部验收要求："
            + repr(sorted(requirement_ids - covered_by_steps))
        )
    owners = {}
    for row in rows or []:
        if isinstance(row, dict):
            for key in list_value(row.get("assesses"), split=True):
                owners.setdefault(key, row.get("n"))
    if owners and len(owners) > 1 and rows and all(
            owner == rows[-1].get("n") for owner in owners.values()
    ):
        errors.append("验收动作不能全部绑定最后一课，必须分别绑定真正教会并独立完成该动作的课程")
    return errors


def normalize_outline_response(raw):
    """Normalize harmless model wrappers before validating the outline contract."""
    if (
        isinstance(raw, dict)
        and not isinstance(raw.get("assessment_requirements"), list)
        and isinstance(raw.get("draft"), dict)
        and isinstance(raw["draft"].get("assessment_requirements"), list)
    ):
        return raw["draft"]
    return raw


def render_glossary(entries):
    def render(entry):
        aliases = entry.get("aliases") or []
        if isinstance(aliases, str):
            aliases = [aliases]
        return (f"**{entry['name']}**:\n{entry['meaning']}\n\n用途：{entry['purpose']}\n\n"
                f"例：{entry['example']}\n\n首次讲解：第{entry['first']}课\n\n"
                + ("_Avoid_: " + "、".join(aliases) if aliases else ""))
    return "# 名词库\n\n## 待掌握\n\n" + "\n\n".join(render(entry) for entry in entries)


def query(folder, name, prompt, provider, limit):
    path = folder / (name + ".json")
    if path.exists():
        record = read(path)
        if record["meta"]["model"] != provider["model"] or record["prompt"] != prompt:
            raise ValueError(f"run configuration changed: {path}")
        return record["response"]
    if not provider.get("api_key"):
        raise RuntimeError(f"offline replay missing {path}")
    for attempt in range(2):
        try:
            response, meta = paid_json(provider, prompt, CostLedger(LEDGER), "/".join(path.parts[-5:]), limit)
            break
        except RuntimeError as exc:
            if "not valid JSON" not in str(exc) or attempt:
                raise
            save(folder / (name + "-format-error.json"), {"error": str(exc), "model": provider["model"]})
            limit = min(30000, limit + 4000)
    save(path, dict(prompt=prompt, response=response, meta=meta))
    print(path, meta["elapsed_ms"], flush=True)
    return response


def outline(folder, subject, provider, guided=False, paired=False, cross=False, reviewer=None):
    n, goal = SUBJECTS[subject]
    spec = assessment(f"学习目标：{goal}\n"
                 "仅设计一个陌生情境的结课实作，不设计课程或课号。返回JSON对象，字符串 task、evidence、failure "
                 "分别写完整交付任务、核对标准、失败条件。"
                 + ("Python课程的checks必须严格按以下7个固定验收动作输出，不能改名、删除、增加、合并或调整顺序："
                    + "、".join(PYTHON_ASSESSMENT_KEYS) + "。每项都是可观察动作。"
                    if subject == "python" else
                    "checks按实际操作先后列出3至6项可观察验收动作。")
                 + "每项仅含key(唯一小写英文单词)、action、evidence、final(布尔值，仅最后一项独立综合交付为true)。"
                 "逐项从学习目标核对，情境材料自足，以结果验收，不能限定实现语法。"
                  + ("最终提交 report.txt，统计有效行、列出所有坏行行号，空白行或任何位置含制表符均为坏行。"
                     if subject == "python" else "")
                  + ("\n" + PYTHON_ASSESSMENT_CONTRACT + PYTHON_ASSESSMENT_OBSERVABLES
                     if subject == "python" else ""),
                  folder, subject, provider)
    prompt = (f"学习目标：{goal}。从以下结课实作反推必要能力，按教学先后严格设计{n}课。\n"
              + json.dumps(spec, ensure_ascii=False) +
              "\n只返回JSON对象lessons数组，每项为对象，包含n(从1递增的整数)、title(简短具体课名)、"
              "requires(仅直接必要前置的更早课号整数数组，无则[])、demo(示范用的具体材料与动作)、"
              "practice(换数据独立练习)、evidence(可观察的新成果)、recover(出错修正)、"
              "assesses(默认[]，仅在能独立完成验收动作的那课填写对应key数组，每个key全课程恰好出现一次，"
              "按checks顺序分配，可同课多项，final交付必须落在最后一课)。"
              "每课都要通过真实直接前置关系支持综合交付，不能把相邻顺序当作依赖。"
              "assessment_steps 中的 key 是固定验收动作ID。每个 key 必须原样出现在恰好一课的 assesses 数组中，"
              "不能改名、合并、遗漏或凭空新增。请先逐项建立 key 到课号的映射，再输出完整课表。"
              "除非结课任务直接需要，不要为了填满课时引入额外代码结构。"
              "stage(阶段成果短语，同阶段完全相同)。每个字段简练，限定30字左右。不能跳步、填充重复、虚构已有材料。"
              "每课 practice 必须自包含：写出具体输入材料/数据和预期输出；若沿用先前课时的练习材料，"
              "必须在本课重复写出该材料的具体内容，不能只写“用第N课练习的……”而省略输入，"
              "否则课件作者可能误用不同数据导致练习答案与预定结果冲突。")
    if guided:
        prompt += "\n" + rules(subject, cross) + (
            "\n课程按阶段连续排列。每课教学成果应实际有增量，不能把单次操作拆成多课。"
            "验收evidence和failure使用字符串。requires只声明实际知识前置。"
        )
    if paired:
        prompt += ("\n" + PAIRED_RULES[subject] + "\n由以下固定课号逐一填充，最后自查课数与能力递进，不漏号：" +
                   ",".join(map(str, range(1, n + 1))))
    if subject == "python":
        prompt += ("\n每课必须另有 introduces 数组，列出本课首次示范的代码结构，未引入填[]。"
                   "只能从以下核心结构中按实际需要选择，后课才能复用。"
                   "其余结构不属于本课程主线，不得出现在introduces、示范代码或必修成果中：" +
                   json.dumps(PYTHON_WEBTOOL_CORE_STRUCTURES, ensure_ascii=False) +
                   "\n本课程24个课时槽位已经固定，必须按以下职责填写。第17课以后只能做"
                   "整合、迁移、边界测试、错误恢复和结课演练，禁止新增代码结构、报告字段或统计指标：\n" +
                    "\n".join(PYTHON_WEBTOOL_LESSON_SLOTS) +
                 "\n验收动作必须按教学可行性绑定：workspace、initialrun在第1课；readinput在第2课；"
                 "badlines在第6课；report在第11课；independent在第18课；final在第24课。"
                 "不要把早期验收动作集中绑定到第23课或其他后期课程。"
                 "\n第2课只演示创建普通文本、读取全文，不得讲解空行/制表符/坏行判定。"
                 "若示范使用 text = ...read() 且 print(text) 并保留末尾换行，必须写明输出末尾会多一个空行"
                 "（因 print 又加了一个换行），不得声称恰好输出两行。")
    revision = prompt
    for attempt in range(5):
        name = "outline" if not attempt else f"outline-correction-{attempt}"
        response = query(folder, name, revision, provider, 16000)
        rows = response.get("lessons")
        errors = outline_errors(rows, subject)
        if not errors:
            try:
                raw = bind_assessment(spec, rows)
                errors.extend(outline_contract_errors(raw))
                if not errors:
                    plan = compile_outline(raw, subject)
                    if cross:
                        if not reviewer or reviewer["model"] != cross_reviewer(provider["model"]):
                            raise RuntimeError("缺少独立评审模型")
                        review = checked_review(query, folder, name + "-review",
                            "独立审核课程大纲。先从目标推导必要动作，再核对验收项与其assesses对应课的独立任务、"
                            "证据、真实前置、材料和知识递进。检查事实错误、填充课、遗漏和虚假依赖。"
                            "Python课程特别检查：第1课必须明确显示并确认PowerShell当前路径以webtool结尾，"
                            "第2课只能创建和读取普通文本，不得要求空行、空格行、制表符或坏行判断；"
                            "input验收动作应绑定到真正教授坏行规则的后续课。当前固定课表中，workspace和initialrun应在第1课，"
                            "readinput应在第2课，badlines应在第6课，report应在第11课，independent应在第18课，"
                            "final必须在第24课。报告无坏行时必须说明空列表的明确输出格式。"
                            "这是大纲，不要求提供课件全文。输出JSON含score(0至100)及findings数组，"
                            "每条含字符串id、evidence、fix、severity(blocking或minor)。仅报告有原文证据的问题。\n"
                            + json.dumps(dict(goal=goal, assessment=spec, lessons=rows), ensure_ascii=False),
                            reviewer, 4500)
                        if review["score"] < 85 or any(f["severity"] == "blocking" for f in review["findings"]):
                            raise ValueError(review["findings"] or "教学评分低于85")
                        save(folder / "approved-outline.json", dict(author=provider["model"],
                             reviewer=reviewer["model"], outline=raw, review=review))
                    save(folder / "plan.json", plan.model_dump(mode="json"))
                    return plan
            except ReviewValidationError:
                raise
            except (KeyError, ValueError, TypeError) as exc:
                errors.append(str(exc)[:1800])
        save(folder / f"{name}-defects.json", errors)
        if attempt and errors == read(folder / f"{previous_name}-defects.json"):
            break
        previous_name = name
        binding_hint = ""
        missing = re.search(r"缺少验收项对应的独立任务\s*(\[[^\]]+\])", " ".join(errors))
        if missing:
            binding_hint = (
                "\n验收绑定修复是硬性要求。逐课检查 assesses 数组，以下 key 当前没有出现："
                + missing.group(1)
                + "。请把每个缺失 key 原样放入真正教会该动作的那一课的 assesses，"
                "并确认每个 key 全课程恰好出现一次。不能只在文字里提到它，也不能遗漏。"
            )
        revision = prompt + "\n以下是待修订的课表。\n" + json.dumps(rows, ensure_ascii=False) + (
            "\n逐项解决下列错误后输出修订后的完整lessons，不能原样返回。\n"
            + json.dumps(errors, ensure_ascii=False) + binding_hint)
    raise ValueError(errors)


def compile_outline(raw, subject):
    n, goal = SUBJECTS[subject]
    rows = raw["lessons"]
    if not set(raw["final_capabilities"]) <= {s["capability"] for s in raw["assessment_steps"] if s.get("covers")}:
        raise ValueError("最终能力必须有明确覆盖验收要求的验收步骤")
    if subject == "python":
        available = {name for _, name, _ in PYTHON_STRUCTURE_GATES}
        for row in rows:
            if not isinstance(row.get("introduces"), list) or set(row["introduces"]) - available:
                raise ValueError(f"第{row['n']}课缺少 introduces 数组或结构名未知、重复")
            available.difference_update(row["introduces"])
    nodes = []
    for r in rows:
        if any(p < 1 or p >= r["n"] for p in r["requires"]):
            raise ValueError("invalid prerequisite")
        requires = list_value(r["requires"], split=True)
        covers = list_value(r["covers"], split=True)
        nodes.append(dict(id=f"cap.{r['n']}", introduces=r.get("introduces"), requires=[
                              f"cap.{p}" if isinstance(p, int) or str(p).isdigit() else str(p)
                              for p in requires
                          ], covers=[
                              str(item) for item in covers
                          ],
                          milestone=r["stage"], **{k: r[k] for k in ("title", "demo", "practice", "evidence", "recover")}))
    raw_requirements = raw.get("assessment_requirements") or []
    raw_steps = raw.get("assessment_steps") or []
    requirements = [
        dict(
            id=item["id"], action=item["action"], evidence=item["evidence"],
            prerequisites=[f"cap.{value}" if isinstance(value, int) or str(value).isdigit() else str(value)
                           for value in list_value(item.get("prerequisites"), split=True)],
            resources=list_value(item.get("resources")), terms=list_value(item.get("terms"), split=True),
        )
        for item in raw_requirements
    ]
    steps = [
        dict(
            id=item["id"], action=item["action"], evidence=item["evidence"],
            capability=f"cap.{item['capability']}" if isinstance(item["capability"], int)
            else item["capability"],
            prerequisites=[f"cap.{value}" if isinstance(value, int) or str(value).isdigit() else str(value)
                           for value in list_value(item.get("prerequisites"), split=True)],
            resources=list_value(item.get("resources")), terms=list_value(item.get("terms"), split=True),
            covers=list_value(item.get("covers"), split=True),
        )
        for item in raw_steps
    ]
    plan = design(dict(goal=goal, lessons=n, sequence=[node["id"] for node in nodes],
                       learner=dict(background=goal.split("。")[0]),
                       assessment=dict(task=text(raw["task"]), evidence=text(raw["evidence"]), failure=text(raw["failure"]),
                                       final_capabilities=raw["final_capabilities"],
                                       requirements=requirements, steps=steps),
                       capabilities=nodes))
    report = evaluate(plan)
    if not report.passed or len(plan.lessons) != n:
        raise ValueError(report.findings)
    return normalize_plan(plan)


FIELDS = ("objective", "prior", "explanation", "demo", "guided", "practice", "solution",
          "recovery", "recall", "result", "next")
LABELS = ("学习目标", "已具备的知识", "新知识与用途", "完整示范", "跟随操作",
          "独立练习", "练习核对", "常见错误与恢复", "主动回忆", "本课成果", "下课衔接")

# Legacy fragments without an outline use the conservative defaults. An
# actual course uses its own ordered demonstrations, never these positions.
PYTHON_STRUCTURE_GATES = (
    (4, "for 循环", r"\bfor\s+\w+\s+in\b"),
    (5, "if 条件", r"\bif\s+"),
    (7, "else 分支", r"\belse\s*:"),
    (12, "with 文件上下文", r"\bwith\s+open\s*\("),
    (13, "continue", r"\bcontinue\b"),
    (14, "函数定义", r"\bdef\s+\w+\s*\("),
    (15, "try/except", r"\btry\s*:|\bexcept(?:\s+\w+)?\s*:"),
    (16, "enumerate", r"\benumerate\s*\("),
    (9, "列表 append", r"\bappend\s*\("),
    (10, "join", r"\.join\s*\("),
    (20, "splitlines", r"\.splitlines\s*\("),
    (21, "max", r"\bmax\s*\("),
    (22, "sorted", r"\bsorted\s*\("),
    (23, "字典 get", r"\.get\s*\(\s*[^,]+,\s*0\s*\)"),
)

PYTHON_TERM_GATES = (
    ("变量", ("变量", "variable")),
    ("赋值", ("赋值", "变量赋值", "assignment")),
    ("缩进", ("缩进", "indentation")),
    ("条件", ("条件", "if 条件", "condition")),
    ("循环", ("循环", "for 循环", "loop")),
    ("函数", ("函数", "function")),
    ("列表", ("列表", "list")),
    ("字典", ("字典", "dictionary", "dict")),
)


def glossary_entries(rows):
    glossary = {}
    for index, row in enumerate(rows, 1):
        for term in row["terms"]:
            glossary.setdefault(term["name"], dict(term, first=index, later=[]))
        body = "\n".join(str(row.get(k, "")) for k in FIELDS)
        for name, entry in glossary.items():
            aliases = entry.get("aliases") or []
            keys = [name] + ([aliases] if isinstance(aliases, str) else aliases)
            if index > entry["first"] and (any(t["name"] == name for t in row["terms"]) or any(
                re.search(r"(?<![A-Za-z0-9])" + re.escape(key) + r"(?![A-Za-z0-9])", body, re.I)
                for key in keys if isinstance(key, str) and key.strip()
            )):
                entry["later"].append(index)
    return list(glossary.values())


def _lesson_number(row):
    match = re.search(r"(\d+)$", str(row.get("id", "")))
    return int(match.group(1)) if match else 0


def _defined_terms(rows):
    defined = set()
    for item in rows:
        for term in item.get("terms") or []:
            if not isinstance(term, dict):
                continue
            for key in ("name", "aliases"):
                value = term.get(key)
                values = value if isinstance(value, list) else [value]
                defined.update(str(v).casefold().strip() for v in values if isinstance(v, str) and v.strip())
    return defined


def _term_was_defined(canonical, aliases, defined):
    candidates = {canonical.casefold(), *(alias.casefold() for alias in aliases)}
    return not candidates.isdisjoint(defined)


def _instructional_text(value):
    """Exclude previews and explicitly deferred content, clause by clause."""
    return "\n".join(
        part for part in re.split(r"[。；，！？\n]", value)
        if not re.search(r"下(?:一|节|次|堂)?课|下次|以后再|后面再|稍后再|只听过|"
                         r"(?:先|暂时|暂|本课)?不(?:引入|使用|讲解|用|涉及|学习)|"
                         r"(?:无|没有|不含|不包含|不得|不要|禁止|不能|避免)"
                         r"[^。；，！？\n]{0,24}(?:空行|空格行|制表符|Tab|坏行)", part)
    )


def _outline_syntax(demo):
    parsed = list(_syntax({"demo": demo}))
    if parsed or "```" in demo:
        return "\n".join(parsed)
    # Outlines can interleave incomplete snippets and Chinese prose.
    prose = re.sub(r"""'(?:\\.|[^'\\\n])*'|"(?:\\.|[^"\\\n])*"|\#[^\n]*""", " ", demo)
    prose = _instructional_text(prose)
    prose = re.sub(r"(?<=[\u4e00-\u9fff])(?=[a-zA-Z])|(?<=[a-zA-Z])(?=[\u4e00-\u9fff])", " ", prose)
    return re.sub(r"\bfor\s*循环", "for line in lines", prose)


def structure_first_use(nodes):
    first = {}
    for i, node in enumerate(nodes, 1):
        if getattr(node, "introduces", None) is not None:
            for name in node.introduces:
                first.setdefault(name, i)
        # A node may introduce one structure explicitly while its planned
        # demonstration already exercises another (e.g. lesson 5 introduces
        # `if` and its plan demo contains `if ... else`).  Both appear for the
        # first time in this lesson, so the plan's own demo must be scanned too.
        demo = _outline_syntax(node.demo)
        for _, name, pattern in PYTHON_STRUCTURE_GATES:
            if re.search(pattern, demo):
                first.setdefault(name, i)
    return first


def _syntax(row):
    for field in FIELDS:
        for code in python_blocks(str(row.get(field, ""))):
            try:
                tree = ast.parse(code)
            except SyntaxError:
                continue
            for token in ast.walk(tree):
                if isinstance(token, ast.Constant) and isinstance(token.value, str):
                    token.value = ""
            yield ast.unparse(tree)


def _python_state(rows):
    body = "\n".join(code for row in rows for code in _syntax(row))
    structures = [
        name for _, name, pattern in PYTHON_STRUCTURE_GATES
        if re.search(pattern, body, re.I)
    ]
    return {
        "已生成课数": len(rows),
        "已出现代码结构": structures,
        "工作区": project_snapshot(rows),
        "最近成果": rows[-1].get("result", "") if rows else "",
        "当前代码来源": "下一课必须从上一课成果继续修改，不能凭空换成另一套程序",
    }


def _planned_tokens(value):
    """Return stable literal tokens that a generated lesson must preserve.

    The outline is allowed to add explanations around a planned activity. It
    is not allowed to silently replace the files, commands, quoted sample
    values, or concrete numbers that make the activity reproducible.
    """
    text = str(value or "")
    tokens = set()
    tokens.update(re.findall(r"`([^`]+)`", text))
    tokens.update(re.findall(r"\b(?:python|py)\s+[A-Za-z0-9_.-]+", text, re.I))
    tokens.update(re.findall(r"(?<![A-Za-z0-9_])[A-Za-z0-9_.-]+\.(?:py|txt|md|json)(?![A-Za-z0-9_])", text, re.I))
    tokens.update(re.findall(r"(?<!UTF-)(?<![0-9])\d+(?![0-9])", text))
    for match in re.findall(r"(?:改为|写入|输入|内容为)[^：:。；\n]{0,12}[：:]\s*([^。；\n]+)", text):
        # Sample items in prose are separated by "、" or Chinese "，"; ASCII
        # commas inside expected numbers (e.g. 坏行行号2,3,5,7,9) are part of
        # one result token, not separate sample items.
        for item in re.split(r"[、，]", match):
            item = re.sub(r"^(?:第?[一二三四五六七八九十0-9]+行)\s*", "", item).strip(" `'\"“”")
            if (item and len(item) <= 16
                    and not re.search(
                        r"末尾|回车|保存|UTF-?8|运行|核对|输出|预测|检查|确认|预期|坏行行号|有效行数|[=()'\"\[\]]",
                        item, re.I)):
                tokens.add(item)
    return {token.strip() for token in tokens if token.strip()}


_TAB_NOTATIONS = (
    re.compile(r"\[\s*(?:tab|制表符)\s*\]", re.I),
    re.compile(r"<\s*(?:tab|制表符)\s*>", re.I),
    re.compile(r"（\s*(?:tab|制表符)\s*）", re.I),
    re.compile(r"\(\s*(?:tab|制表符)\s*\)", re.I),
    re.compile(r"⇥"),
    re.compile(r"\\t"),
)


def _normalize_tab_notation(value):
    """Normalize visual tab notation so prose can describe tab-containing samples.

    Planned practice text often contains real tab characters (``x\\ty``), while
    lessons may present the same sample in prose as ``x[Tab]y`` or ``x⇥y``.
    Both describe the same reproducible input; the workspace text and replay
    still enforce the actual bytes.
    """
    text = str(value or "")
    for pattern in _TAB_NOTATIONS:
        text = pattern.sub("\t", text)
    return text


def planned_content_errors(row, planned):
    """Check the generated lesson against its immutable outline activity."""
    if not planned:
        return []
    generated_practice = str(row.get("practice", ""))
    normalized_practice = _normalize_tab_notation(generated_practice)
    generated_demo = str(row.get("demo", ""))
    planned_practice = str(planned.get("practice", ""))
    missing = []
    for token in sorted(_planned_tokens(planned_practice)):
        if token not in generated_practice and _normalize_tab_notation(token) not in normalized_practice:
            missing.append(token)
    # File names and commands in the demonstration are also execution
    # contracts. They must survive even when the prose around them changes.
    for token in sorted(_planned_tokens(planned.get("demo", ""))):
        if (("." in token and re.search(r"\.(?:py|txt|md|json)$", token, re.I))
                or re.match(r"^(?:python|py)\s+", token, re.I)) and generated_demo and token not in generated_demo:
            missing.append(token)
    if missing:
        return [f"{row.get('id')} 改写了 planned 练习契约，缺少原定内容：{', '.join(missing[:8])}"]
    # A temporary rename-and-restore workflow is an executable step, not a
    # decorative mention of two filenames.  Keeping the names while dropping
    # the backup/rename/restore actions leaves the learner unable to perform
    # the planned practice.
    planned_workflow = "\n".join(str(planned.get(key, "")) for key in ("practice", "demo", "evidence"))
    generated_workflow = generated_practice + "\n" + generated_demo
    if ("临时" in planned_workflow and "恢复" in planned_workflow
            and re.search(r"改名|重命名|替换", planned_workflow)):
        missing_actions = []
        if not re.search(r"改名|重命名|替换", generated_workflow):
            missing_actions.append("改名/替换")
        if not re.search(r"恢复|改回|还原", generated_workflow):
            missing_actions.append("恢复原文件名")
        if missing_actions:
            return [f"{row.get('id')} 改写了 planned 练习契约，缺少流程动作：{'、'.join(missing_actions)}"]
    return []


def batch_material_errors(subject, rows, previous, first=None, *, workspaces=False, planned=None):
    history = list(previous)
    defects = []
    planned_by_id = {
        str(item.get("id")): item for item in (planned or [])
        if isinstance(item, dict) and item.get("id")
    }
    for row in rows:
        defects.extend(material_errors(subject, row, history, first))
        if planned_by_id:
            defects.extend(planned_content_errors(row, planned_by_id.get(str(row.get("id")))))
        if subject == "python" and workspaces:
            defects.extend(f"{row['id']} {msg}" for msg in project_errors(row, history))
        history.append(row)
    return defects


def canonicalize_workspace(rows, replay_runtime):
    """Derive executable stdout/report facts from the isolated runtime."""
    corrections = []
    for row in rows:
        if not isinstance(row.get("workspace"), dict):
            continue
        targets = [row["workspace"]]
        variants = row["workspace"].get("variants", [])
        if isinstance(variants, list):
            targets.extend(item for item in variants if isinstance(item, dict))
        for target in targets:
            # ``workspace.input`` is the file the lesson program actually reads.
            # A variant's ``input`` names the source file (for example other.txt)
            # that the rendered instructions temporarily rename to primary input
            # (data.txt) before running.  Replaying a variant under its source
            # name falsely produced FileNotFoundError and rewrote correct outputs.
            run_target = target
            main_input = row["workspace"].get("input")
            if target is not row["workspace"] and isinstance(main_input, str) and main_input:
                run_target = {**target, "input": main_input}
            snapshot = project_snapshot([row], run_target)
            try:
                observed, errors = replay_runtime.observe(snapshot)
            except (KeyError, TypeError, ValueError) as exc:
                corrections.append(dict(id=row.get("id"), variant=target.get("id"),
                                        errors=[str(exc)]))
                continue
            if errors:
                continue
            for key in ("stdout", "report"):
                if target.get(key) != observed[key]:
                    corrections.append(dict(id=row["id"], variant=target.get("id"),
                                            field=key,
                                            declared=target.get(key),
                                            observed=observed[key]))
                    target[key] = observed[key]
    return corrections


def workspace_verification(rows, replay_runtime):
    """Expose isolated replay facts so reviewers do not miscount materials.

    Reviewers repeatedly reported missing lines or wrong newlines while the
    workspace had already been replayed and canonicalized.  Passing the
    measured line breakdown and observed terminal/report output gives them a
    deterministic reference instead of asking them to simulate ``print`` and
    implicit newlines mentally.
    """
    checks = []
    for row in rows:
        workspace = row.get("workspace")
        if not isinstance(workspace, dict):
            continue
        targets = [("base", workspace)]
        variants = workspace.get("variants", [])
        if isinstance(variants, list):
            targets.extend((str(item.get("id") or f"variant-{index}"), item)
                           for index, item in enumerate(variants) if isinstance(item, dict))
        for variant_id, target in targets:
            run_target = target
            main_input = row["workspace"].get("input")
            if variant_id != "base" and isinstance(main_input, str) and main_input:
                run_target = {**target, "input": main_input}
            snapshot = project_snapshot([row], run_target)
            try:
                observed, errors = replay_runtime.observe(snapshot)
            except (KeyError, TypeError, ValueError):
                continue
            if errors:
                continue
            text = str(target.get("text") or "")
            lines = text.split("\n")
            if lines and lines[-1] == "":
                lines.pop()
            checks.append(dict(
                id=row.get("id"), variant=variant_id, input=target.get("input"),
                run_input=run_target.get("input"),
                line_count=len(lines),
                lines=[f"{number}: {line.replace(chr(9), '<TAB>') or '(空行)'}"
                       for number, line in enumerate(lines, 1)],
                observed_stdout=observed.get("stdout"), observed_report=observed.get("report"),
                matches_declared=(target.get("stdout") == observed.get("stdout")
                                  and target.get("report") == observed.get("report")),
            ))
    return checks


def material_errors(subject, row, previous=(), first=None):
    body = "\n".join(str(row.get(k, "")) for k in FIELDS)
    problems = []
    if subject == "python":
        lesson = _lesson_number(row)
        all_rows = [*previous, row]
        syntax = "\n".join(_syntax(row))
        # Only inspect actual Python snippets. Chinese punctuation in normal
        # prose is valid, while a full-width comma or colon inside a code
        # fence makes the example impossible to run.
        fenced = re.findall(r"(?im)^```(?:python|py)[ \t]*\r?\n(.*?)^```[ \t]*\r?$", body, re.S)
        code_blocks = fenced or [
            line for line in body.splitlines()
            if re.match(r"^\s*(?:print|if|for|while|with|[A-Za-z_]\w*\s*=|from|import)\b", line)
        ]
        invalid_punctuation = {
            "“": "中文引号（左双引号）", "”": "中文引号（右双引号）",
            "‘": "中文引号（左单引号）", "’": "中文引号（右单引号）",
            "，": "中文逗号", "：": "中文冒号", "；": "中文分号",
            "（": "中文左括号", "）": "中文右括号",
            "［": "中文左方括号", "］": "中文右方括号",
            "｛": "中文左花括号", "｝": "中文右花括号",
        }
        def code_without_literals(code):
            """Keep punctuation checks on Python syntax, not string contents."""
            masked = list(code)
            try:
                tokens = tokenize.generate_tokens(io.StringIO(code).readline)
                for token in tokens:
                    if token.type in (tokenize.STRING, tokenize.COMMENT):
                        start_row, start_col = token.start
                        end_row, end_col = token.end
                        lines = code.splitlines(keepends=True)
                        if start_row == end_row:
                            offset = sum(len(line) for line in lines[:start_row - 1])
                            for index in range(offset + start_col, offset + end_col):
                                masked[index] = " "
                        else:
                            offsets = [0]
                            for line in lines:
                                offsets.append(offsets[-1] + len(line))
                            for row_index in range(start_row - 1, end_row):
                                left = offsets[row_index] + (start_col if row_index == start_row - 1 else 0)
                                right = offsets[row_index + 1] if row_index < end_row - 1 else offsets[end_row - 1] + end_col
                                for index in range(left, right):
                                    masked[index] = " "
            except (tokenize.TokenError, IndentationError):
                # A malformed snippet still needs a useful punctuation error.
                masked = list(re.sub(r"'(?:\\.|[^'\\\n])*'|\"(?:\\.|[^\"\\\n])*\"", " ", code))
            return "".join(masked)

        found = next(
            (mark for code in code_blocks for mark in invalid_punctuation
             if mark in code_without_literals(code)),
            None,
        )
        if found:
            problems.append(
                f"{row.get('id')} Python代码含{invalid_punctuation[found]}，必须使用ASCII半角标点"
            )
        for default, name, pattern in PYTHON_STRUCTURE_GATES:
            minimum = default if first is None else first.get(name)
            if not re.search(pattern, syntax):
                continue
            if minimum is None:
                problems.append(f"{row.get('id')} 使用大纲未安排的{name}，先补充对应示范")
            elif lesson < minimum:
                problems.append(f"{row.get('id')} 提前使用{ name }，应在第{minimum}课或之后首次出现")

        defined = _defined_terms(all_rows)
        instruction = _instructional_text(body)
        for canonical, aliases in PYTHON_TERM_GATES:
            if _term_was_defined(canonical, aliases, defined):
                continue
            def used_as_term(alias):
                if canonical == "列表" and alias == "列表":
                    # UI prose such as “文件列表” or “目录列表” is not the
                    # Python list concept and must not block the first lesson.
                    return bool(re.search(
                        r"(?<!文件)(?<!目录)(?<!项目)(?<!网页)(?<!返回)(?<!结果)(?<!参数)(?<!选项)列表",
                        instruction,
                    ))
                return bool(re.search(
                    r"(?<![a-zA-Z0-9_])" + re.escape(alias) + r"(?![a-zA-Z0-9_])"
                    if alias.isascii() else re.escape(alias),
                    instruction,
                    re.I,
                ))
            if any(used_as_term(alias) for alias in aliases):
                problems.append(f"{row.get('id')} 正文首次使用术语“{canonical}”但当前课及前课没有名词定义")

        claimed_outcome = " ".join(str(row.get(field, "")) for field in ("objective", "result", "evidence"))
        if re.search(r"跳过坏行|坏行不崩溃", claimed_outcome, re.I):
            demo = "\n".join(_syntax({"demo": row.get("demo", "")}))
            if not re.search(r"\bif\s+", demo):
                problems.append(f"{row.get('id')} 声称跳过坏行，但示范缺少过滤分支")

        # Planned lesson 1 is a pure print lesson: open the folder, save
        # main.py, run it.  Assigning to a variable first appears in lesson 2
        # when the opened file is stored under a name.  Reject both claiming
        # the concept in lesson 1 without code and silently smuggling an
        # unplanned assignment or glossary entry into the first lesson.
        if lesson == 1:
            if re.search(r"(?m)^\s*[A-Za-z_]\w*\s*=[^=]", syntax):
                problems.append(
                    f"{row.get('id')} 第1课按计划只运行 print，不得提前引入变量赋值；请恢复 planned.demo 的 print 写法"
                )
            claimed_first = " ".join(
                str(row.get(field, "")) for field in ("objective", "result", "evidence")
            )
            if re.search(r"变量|赋值", _instructional_text(claimed_first)):
                problems.append(
                    f"{row.get('id')} 第1课示范只有 print，objective、result、evidence 不得声称学习“变量/赋值”"
                )
            first_terms = set()
            for term in row.get("terms") or []:
                if not isinstance(term, dict):
                    continue
                for key in ("name", "aliases"):
                    value = term.get(key)
                    items = value if isinstance(value, list) else [value]
                    first_terms.update(str(item) for item in items if item)
            if re.search(r"变量|赋值", " ".join(first_terms)):
                problems.append(
                    f"{row.get('id')} 第1课按计划不引入变量与赋值，terms 不得提前定义这些词"
                )

        # A stripped value no longer contains leading/trailing tabs. Checking
        # "\t" in that value silently accepts malformed input.
        if re.search(r"\b(?:s|stripped)\s*=\s*line\.strip\s*\(\s*\)", body, re.I):
            if re.search(r"""["']\\t["']\s+in\s+(?:s|stripped)\b""", body, re.I):
                problems.append(f"{row.get('id')} 在 strip() 后检查制表符，必须在原始 line 上检查")

        # The source contract requires a precise explanation of why the
        # original line is used.  Vague claims that strip() removes tabs
        # make beginners believe the operation also removes tabs in the
        # middle of a line, and reviewers have correctly treated that as a
        # blocking teaching defect.
        prose_body = re.sub(r"```.*?```", "", body, flags=re.S)
        teaches_strip = bool(re.search(
            r"strip\s*\(\s*\)[^。；！？\n]{0,40}(?:去掉|删除|移除|去除|清除|只去|会去|能去)",
            prose_body, re.I,
        ))
        if (lesson >= 6
                and re.search(r"(?:制表符|Tab|\\t)", prose_body, re.I)
                and re.search(r"\bstrip\s*\(", prose_body, re.I)
                and teaches_strip):
            # A clause such as “strip()：它只去掉字符串开头和结尾的空白”
            # is accurate even though “它只去掉” appears right after
            # strip().  Only an unqualified claim that strip() removes
            # tab characters is inaccurate.
            inaccurate_strip = None
            for clause in re.split(r"[。；！？\n]", prose_body):
                if not re.search(r"strip\s*\(\s*\)", clause, re.I):
                    continue
                if re.search(r"去掉|删除|移除|去除", clause) and re.search(r"制表符|Tab|\\t", clause, re.I):
                    if not re.search(r"开头和结尾|首尾|两端|开头或结尾|开头或末尾|起始和结束", clause):
                        inaccurate_strip = clause
                        break
            precise_strip = (
                re.search(
                    r"(?:开头和结尾|开头或结尾|开头与结尾|开头和末尾|开头或末尾|首尾|两端|左右两端"
                    r"|起始和结束|结尾和开头)[^。；，！？\n]{0,36}(?:空白|空格|制表符|Tab|\\t)",
                    prose_body, re.I,
                )
                and (
                    re.search(
                        r"(?:不会|不能|不會|无法|不|只)[^。\n]{0,24}(?:去掉|删除|移除|去除|处理|动)"
                        r"[^。\n]{0,24}(?:行中间|中间|行内|内部|行中|夹在|文本中间|字符串中间)",
                        prose_body, re.I,
                    )
                    or re.search(
                        r"(?:行中间|中间|行内|内部|行中|文本中间|字符串中间)[^。\n]{0,24}(?:制表符|Tab|\\t)"
                        r"[^。\n]{0,24}(?:不会|不能|不會|无法|不受影响|不影响|不变|保留|不动|不)",
                        prose_body, re.I,
                    )
                    or re.search(
                        r"(?:但|而|只是)[^。\n]{0,12}(?:行中间|中间|行内|内部)[^。\n]{0,24}(?:保留|不动|不受影响|不影响)",
                        prose_body, re.I,
                    )
                )
            )
            if inaccurate_strip or not precise_strip:
                problems.append(
                    f"{row.get('id')} 对 strip() 与制表符的解释不精确，必须说明只去掉首尾空白、不会去掉行中间制表符"
                )

        # The first lesson establishes that the learner has already entered
        # the webtool folder before saving the file.  Repeating the folder in
        # the filename creates webtool\webtool\main.py or leaves the learner
        # unsure which location is meant.  Treat this as a contract error at
        # the material boundary so repairs cannot keep reintroducing it.
        if lesson == 1 and re.search(
                r"另存为\s*[`'\"]?webtool[\\/]+main\.py",
                body,
                re.I,
        ):
            problems.append(
                "首课已进入webtool文件夹，另存为时文件名必须是main.py，不能再次写webtool\\main.py"
            )

        # Do not let self-correcting arithmetic or output survive into a
        # beginner lesson as if both values were valid.
        if re.search(r"(?:预期输出|最终输出|答案).{0,30}(?:错误|不对|写错|改为|更正)|"
                     r"(?:前面写成|原先写成|其实输出|实际上输出).{0,20}(?:应为|正确是|改为)", body, re.I):
            problems.append(f"{row.get('id')} 包含自我纠错式输出，必须只保留一个核对后的正确结果")

        # Recovery text is allowed to mention a dangerous action while
        # explaining how to recover from it.  Only positive teaching fields
        # can trigger the forbidden double-click check.
        instructional_body = "\n".join(
            str(row.get(key, ""))
            for key in ("objective", "explanation", "demo", "guided", "practice")
        )
        # The direct object of the double-click must be main.py.  "双击进入
        # webtool" (the folder, explicitly required by the plan) followed by
        # "地址栏输入" is not a double-click on the script.
        actual_double_click = re.search(
            r"(?<!不要)(?<!请勿)(?<!切勿)(?<!不能)(?<!避免)"
            r"(?:双击(?:打开|进入|编辑)?\s*`?main\.py`?|`?main\.py`?(?:里|中|上)?\s*双击(?:打开|进入|编辑)?)"
            r"[^。；;\n]{0,28}(?:输入|写|编辑)",
            instructional_body, re.I
        ) or re.search(
            # "创建 main.py，双击打开它" has an anaphoric object, not a direct
            # file name.  Only opening/editing/running the script is forbidden;
            # "双击进入 webtool" (the folder) stays valid.
            r"`?main\.py`?[^。；;\n]{0,16}(?<!不要)(?<!请勿)(?<!切勿)(?<!不能)(?<!避免)"
            r"双击\s*(?:打开|编辑|运行|进入)?\s*(?:它|该文件|这个文件|此文件)",
            instructional_body, re.I
        )
        if actual_double_click:
            problems.append("双击 .py 可能运行脚本。请先打开记事本再选择文件。")
        if re.search(r"\bSet-Content\b|\bWriteAllText\b", instruction, re.I):
            problems.append("不要在课件正文自定义生成特殊空白文件的 PowerShell 命令，引用系统提供的工作区准备命令")
        if lesson == 1 and re.search(r"\b(?:cd|hello\.py)\b|myfirst", instruction, re.I):
            problems.append(
                "首课必须沿用 webtool/main.py 和资源管理器地址栏打开 PowerShell 的路径，不得引入未教授的目录或文件命令；"
                "即使作为“路径不正确”时的备用办法，也不要写 cd 或其他切换目录命令，只说明重新从资源管理器地址栏输入 powershell 打开窗口"
            )
    if subject == "english":
        def sentences(value):
            clean = re.sub(r"[*`_]", "", str(value))
            return {" ".join(s.casefold().split()) for s in
                    re.findall(r"[A-Za-z]+(?:[ ,']+[A-Za-z]+){2,}(?=[.!?。！？]|$)", clean)}
        practice = sentences(row.get("practice", ""))
        if re.search(r"\bunless\b", body, re.I):
            problems.append("本入门练习限定用 if、do not 和 except，不能引入 unless。")
        seen = sentences(row.get("demo", "")) | sentences(row.get("guided", ""))
        for prior in previous:
            for field in ("demo", "guided", "practice"):
                seen.update(sentences(prior.get(field, "")))
        for sentence in sorted(seen & practice):
            problems.append(f"独立练习照搬已演示的句子 {sentence}")
    return problems


def select_current(content, batch, previous):
    """Discard only an unsolicited prefix of known lessons. Never fill missing IDs."""
    rows = content.get("lessons")
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        return content
    ids = [row.get("id") for row in rows]
    wanted = [n.id for n in batch]
    if (len(rows) > len(batch) and ids[-len(batch):] == wanted
            and len(set(ids)) == len(ids)
            and set(ids[:-len(batch)]) <= {row["id"] for row in previous}):
        return {"lessons": rows[-len(batch):]}
    return content


def check_batch(response, nodes, previous):
    findings = []
    rows = response.get("lessons")
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows) or [r.get("id") for r in rows] != [n.id for n in nodes]:
        return ["课件ID、数量或顺序与课程计划不一致"]
    demos = {r["demo"].strip() for r in previous}
    for row in rows:
        for field in FIELDS:
            if not isinstance(row.get(field), str) or not row[field].strip():
                findings.append(f"{row['id']} 缺少 {field}")
        if isinstance(row.get("demo"), str):
            if row["demo"].strip() in demos:
                findings.append(f"{row['id']} 示范与已有内容完全重复")
            demos.add(row["demo"].strip())
        terms = row.get("terms")
        if not isinstance(terms, list) or any(
            not isinstance(term, dict) or any(not isinstance(term.get(key), str) or not term[key].strip()
                                               for key in ("name", "meaning", "purpose", "example"))
            for term in terms
        ):
            findings.append(f"{row['id']} 名词库格式错误")
    return findings


def validate_review(review):
    if not isinstance(review, dict):
        raise ReviewValidationError("review JSON must be an object")
    if (type(review.get("score")) not in (int, float) or not 0 <= review["score"] <= 100
            or not isinstance(review.get("findings"), list)
            or any(not isinstance(f, dict) or f.get("severity") not in ("blocking", "minor")
                   or not all(isinstance(f.get(k), str) and f[k].strip() for k in ("id", "evidence", "fix"))
                   for f in review["findings"])):
        raise ReviewValidationError("invalid independent review")
    return review


def normalize_review(review):
    """Drop non-issues and fix representational drift before strict review validation.

    Reviewers often confirm a lesson with a ``minor`` finding whose evidence says
    "no problem" and whose ``fix`` is empty.  That is not an actionable finding
    and must not fail the whole review as a format error.  Real blocking issues
    still require original evidence; only their wording of the repair hint is
    normalized.
    """
    if not isinstance(review, dict):
        return review
    findings = review.get("findings")
    if not isinstance(findings, list):
        return review
    cleaned = []
    positive = re.compile(r"^\s*(无问题|没有问题|未发现问题|没发现|无需修改|不需要修改|无需调整|正确|良好|通过验证|通过|符合要求|一致|无实质错误)")
    levels = {
        "阻断": "blocking", "blocker": "blocking", "critical": "blocking", "high": "blocking", "major": "blocking",
        "建议": "minor", "提示": "minor", "轻微": "minor", "low": "minor", "info": "minor", "suggestion": "minor",
    }
    for item in findings:
        if not isinstance(item, dict):
            return review
        row = dict(item)
        severity = row.get("severity")
        if isinstance(severity, str):
            severity = severity.strip().lower()
            row["severity"] = levels.get(severity, severity)
        else:
            return review
        evidence = row.get("evidence")
        text = evidence.strip() if isinstance(evidence, str) else ""
        fix = row.get("fix")
        fix_text = fix.strip() if isinstance(fix, str) else ""
        if row["severity"] == "minor":
            if not fix_text or positive.match(text):
                continue
            if not text:
                row["evidence"] = fix_text
        elif row["severity"] == "blocking":
            if not text:
                return review
            if not fix_text:
                row["fix"] = "按 evidence 指出的具体问题修正对应课时的字段，使课件与 planned 基线一致后重新核对。"
        else:
            return review
        ident = row.get("id")
        row["id"] = ident.strip() if isinstance(ident, str) and ident.strip() else "review"
        cleaned.append(row)
    result = dict(review)
    result["findings"] = cleaned
    return result


def checked_review(fetch, folder, name, prompt, provider, limit):
    for retry in range(3):
        key = name if not retry else f"{name}-format-{retry}"
        response = fetch(folder, key, prompt, provider, limit)
        try:
            return dict(validate_review(normalize_review(response)), format_retries=retry)
        except ReviewValidationError as exc:
            save(folder / f"{key}-invalid.json", dict(category=exc.category, reason=str(exc)))
            if retry == 2:
                raise
            prompt += "\n上次评审格式不完整。请完整复核原稿，每条问题必须有 id、severity、evidence、fix。"


def review_batch(folder, name, goal, nodes, previous, content, provider, paired=False, verified=None):
    prompt = (
        "你是独立教学质量评审员。按声明的初学者画像，逐步模拟每课首次实际操作。"
        "如有未教授术语、无来源材料、跳步、事实错误、不能完成的练习、重复、目标未覆盖，"
        "必须给出具体证据及修订建议，特别检查完整示范、独立练习和答案是否真的正确。"
        "评审当前课时必须以 planned 中该课的 demo、practice、evidence、recover 和 requires 为直接基线；"
        "objective、prior 是课件生成的概括，必须与 planned 一致且不得虚报本课没有实际做到的内容。"
        "goal 是整门课程的终点，后续能力可以按 planned 的顺序延后教授。"
        "不得因为当前课尚未引入后续课才会出现的循环、条件、统计、报告或其他结构而报 blocking，"
        "除非当前课自己的 planned 目标已经声称要完成这些内容，或当前课无法为下一课提供其声明的成果。"
        "过渡课可以只建立输入、观察或操作习惯，但必须有与 planned 一致的真实学习增量。"
        "planned 是课程顺序的权威来源。不要把模型自行改写的练习、文件名或命令当成新的要求，"
        "应指出它与 planned 不一致并要求恢复。workspace 只描述完整示范的可执行材料，不要求它与 practice 的输入完全相同，"
        "也不要因为 demo 和 practice 有意使用不同数据而报问题。"
            "对Python首课检查文件夹、终端、扩展名、保存代码、准确命令和输出；数学检查每个计算；英语逐句核对翻译。"
            "严重度判定：blocking 仅用于事实、代码、命令或输出错误，材料缺失或不可用，练习无法完成，答案错误，"
            "跳步使用尚未教授的概念或命令，与 planned 指定的文件、命令、数据、输出不一致，"
            "或 objective 声称学到的内容在示范和练习中通篇没有出现。"
        "表达偏好、可选的补充说明、行文取舍和更好的讲法一律判 minor。"
        "若问题来自 planned 本身的措辞歧义，或修改建议会引入 planned 之外的新概念、新命令、新函数"
        "（例如额外加变量赋值、python -c 或 repr 检查），不要判 blocking，也不要要求作者添加这些内容；"
        "按 planned 的字面基线评估。同一问题在所有轮次保持同一严重度。"
        "planned.demo、practice、evidence、recover 是给作者的设计摘要，允许用自然语言或单行伪代码概括"
        "（如“if not line.strip(): print(...)”“for line in f: print(line)”），不要求摘要本身可直接运行或逐字展开缩进。"
        "只要课件 content 的 explanation/demo/practice/answer 给出与 planned 目标、代码行为、文件、命令与输出一致的"
        "完整可运行代码且缩进正确，就不得以 planned 摘要为单行、未展开缩进或未给出完整文件为由判 blocking，"
            "也不得要求作者修改 planned 或重复贴出完整文件；只有课件实际代码非法、行为或输出与 planned 承诺不一致、"
            "缺少完整示范/练习/答案，或课件照抄 planned 的单行写法导致无法运行时才判 blocking。"
            "fix 建议必须保持 planned 明确写出的数据、条件与预期结果；若发现课件练习输入数据与 planned 明确预期不符，"
            "应建议修改输入数据以命中 planned 预期，不得建议改写 planned 已明确的预期输出。"
            "输出JSON：findings数组，每项含id、evidence、fix、severity(blocking或minor)，"
        "score为0到100的教学质量整数。不要因为结构完整就给高分。\n"
        + json.dumps(dict(goal=goal, previous=previous, planned=[n.model_dump() for n in nodes],
                          content=content, verified_workspace=verified or []), ensure_ascii=False)
    )
    if any("workspace" in row for row in content.get("lessons", []) if isinstance(row, dict)):
        prompt += ("\nworkspace是实际随课提供的示范材料，渲染时会在示范前给出文件切换指引、"
                   "可见换行和Tab图示、PowerShell精确写入命令。核对完整代码、输入、输出和练习，不要假设编辑器行为。"
                   "这些准备数据块由引擎在示范前自动插入，题目会写明“系统会在示范前准备好 data.txt/输入材料”"
                   "并由渲染器执行精确写入命令；这是合法的教材表述，不得以 explanation 没有重复手动创建、改名或"
                   "替换文件的步骤为由判 blocking。只有 planned.demo 明确要求学员亲手建文件（如首课、第2课的手动建文件），"
                   "或 practice/evidence 要求学员自行修改、改名、恢复文件而正文和答案均未写出可执行步骤时，才检查手动步骤。"
                   "若planned.demo没有逐字写出输入文件内容而本课workspace.text已经给出，视为材料已提供并已随渲染指引在前，"
                   "不得以“未指定data.txt内容/未说明先改成某内容”为blocking；只有workspace、stdout、demo代码与planned目标"
                   "互相矛盾或据此确实无法完成练习时才是blocking。"
                   "workspace.text 与 workspace.variants[].text 是带末尾换行的 JSON 字符串；必须按字面逐行完整列出后再判断："
                   "末尾的 \\n 只是最后一行的结束符，不代表少一行；中间连续两个 \\n 才产生一个空行。"
                   "例如 '\\na\\tb\\n\\n' 是 3 行（空行、a<Tab>b、空行），"
                   "'红\\n\\na\\tb\\n绿\\n\\t开头\\n蓝\\nx\\ty\\n黄\\n' 是 8 行且包含“蓝”。"
                   "只有在你能指出 text 中确实不存在、且按 text 实算的 stdout/report 与现有 stdout/report 不一致时，"
                   "才可判 workspace 缺行；不得仅凭行数估数或漏看最后一行就判 blocking。"
                   "verified_workspace 是隔离运行环境对 workspace 的实际回放结果：lines 给出了 text 的真实逐行编号"
                   "（<TAB> 表示制表符，(空行) 表示空行），observed_stdout/observed_report 是程序真实输出，"
                   "matches_declared 表示现有 workspace 是否与实测完全一致。判断行数、缺行、stdout、report 前"
                   "必须先对照 verified_workspace；已 matches_declared=true 的材料不得再报告输出、换行、空行或"
                   "缺行类 blocking。variants 的 input 是替换前的源文件名，系统会把该文件改名为 data.txt 后再运行"
                   " python main.py，stdout/report 是替换后的实测结果；不要因 input 不是 data.txt 就误判为缺少"
                   " data.txt 或程序无法读取。若你认为回放结果本身有误，必须给出可直接复现的反例。")
    prompt += ("\n复习、演练或边界测试课（planned.introduces 为空且 planned 不改程序）必须保持上一课最终 main.py 逐字不变。"
               "历史程序若在坏行列表为空时终端打印“坏行行号：”（冒号后为空串）、仅 report.txt 写“坏行行号：无”，"
               "则课件照此写终端输出是正确且一致的；不得要求作者为了终端显示“无”而改写已有 print 条件，"
               "也不得把这种与历史代码一致的空串判为 blocking。反过来，若课件擅自改了历史代码或把终端输出写成“无”"
               "以迎合 report，则应按“与历史/planned 不一致”处理。"
               "planned.practice/evidence 明确要求的流程动作（例如临时把陌生文件改名为 data.txt 运行并恢复原名）"
               "若在 practice 和 demo 中都未写出可执行步骤，属于练习无法完成，判 blocking；只给新数据不算完成。")
    if paired:
        prompt += ("\n逐课核对。只报有原文证据的问题，每项证据与建议各限80字，id严格用课号cap.N。"
                   "阻断指事实性错误、实质跳步、材料缺失、答案不成立或任务无法完成。"
                   "表达偏好是minor。检查完整上下文，已提供的材料不重复要求。")
    return checked_review(query, folder, name, prompt, provider, 8000)


def resume_state(folder, ordered, batch_size):
    """Load a previous run's accepted prefix so tuning can continue at a batch boundary.

    Only complete batches already recorded in draft-lessons.json are kept; a
    failed batch and everything after it is regenerated from scratch.
    """
    draft = folder / "draft-lessons.json"
    if not draft.is_file():
        raise ValueError("缺少 draft-lessons.json，无法从检查点续跑")
    saved = read(draft)
    if not isinstance(saved, list):
        raise ValueError("draft-lessons.json 格式无效，无法续跑")
    expected_ids = [node.id for node in ordered]
    kept_rows = []
    for row in saved:
        if not isinstance(row, dict) or not row.get("id"):
            break
        kept_rows.append(row)
    got_ids = [row["id"] for row in kept_rows]
    if got_ids != expected_ids[:len(got_ids)]:
        raise ValueError("续跑草稿的课程序号与计划不一致")
    passed_batches = len(got_ids) // batch_size
    count = passed_batches * batch_size
    previous = kept_rows[:count]
    expected_batches = [f"lessons-{i + 1:03d}" for i in range(0, count, batch_size)]
    accepted = {}
    for audit in read(folder / "audit.json") if (folder / "audit.json").is_file() else []:
        batch = audit.get("batch")
        review = audit.get("review") or {}
        if (batch in expected_batches and not audit.get("defects")
                and review.get("score", 0) >= 85 and (folder / f"{batch}.json").is_file()
                and all(not isinstance(f, dict) or f.get("severity") == "minor"
                        for f in review.get("findings", []))):
            accepted[batch] = audit
    if len(accepted) != len(expected_batches):
        missing = sorted(set(expected_batches) - set(accepted))
        raise ValueError(f"续跑检查点不完整，缺少已通过批次审计：{missing}")
    return previous, [accepted[name] for name in expected_batches]


def salvage_pending_batch(folder, name, batch, previous, first, subject, cross,
                          replay_runtime, audits):
    """Adopt an already reviewed pending batch whose only blocker was a fixed validator.

    A failed run leaves ``lessons-NNN.json``, ``repair-k.json`` and
    ``review-k.json`` behind.  After validator or prompt rules are fixed, the
    latest reviewed candidate can be re-checked deterministically instead of
    paying the model to regenerate the same batch.  The caller still only
    accepts it when the review and every deterministic gate pass now.
    """
    audit_file = folder / "audit.json"
    raw_audits = read(audit_file) if audit_file.is_file() else []
    records = {item.get("round"): item for item in raw_audits if item.get("batch") == name}
    base = folder / f"{name}.json"
    if not base.is_file():
        return None
    content = read(base).get("response")
    candidate = None
    for attempt in range(4):
        if attempt:
            repair = folder / f"{name}-repair-{attempt}.json"
            prior = records.get(attempt - 1)
            if not repair.is_file() or prior is None:
                break
            patch = read(repair).get("response")
            content = patch if prior.get("defects") else apply_corrections(content, patch)
        review_file = folder / f"{name}-review-{attempt}.json"
        if not review_file.is_file():
            break
        review = read(review_file).get("response")
        candidate = (attempt, content, review)
    if candidate is None:
        return None
    attempt, content, review = candidate
    if not isinstance(review, dict) or review.get("score", 0) < 85:
        return None
    findings = review.get("findings") or []
    if any(not isinstance(item, dict) or item.get("severity") != "minor" for item in findings):
        return None
    if cross:
        content = select_current(content, batch, previous)
    defects = check_batch(content, batch, previous)
    if not defects:
        defects.extend(batch_material_errors(
            subject, content.get("lessons", []), previous, first, workspaces=cross,
            planned=[n.model_dump() for n in batch],
        ))
    if not defects and replay_runtime is not None:
        for row in content.get("lessons", []):
            defects.extend(f"{row.get('id')} 回放失败：{error}"
                           for error in replay_runtime.check(project_snapshot([row])))
    if defects:
        return None
    return dict(content=content, review=review, attempt=attempt, defects=[], workspace_corrections=[])


def generate_course(folder, subject, plan, provider, batch_size, guided=False, reviewer=None, cross=False,
                    resume=False):
    nodes = {node.id: node for node in plan.request.capabilities}
    ordered = [nodes[lesson.id] for lesson in plan.lessons]
    first = structure_first_use(ordered) if subject == "python" else None
    previous = []
    audits = []
    replay_runtime = None
    replay_unavailable = None
    replay_passed = 0
    resume_offset = 0
    if resume:
        previous, audits = resume_state(folder, ordered, batch_size)
        resume_offset = len(previous)
    save(folder / "report.json", dict(complete=False, release_approved=False, unresolved=["initializing"]))
    if subject == "python" and cross:
        try:
            from wasi_replay import IsolatedPython
            replay_runtime = IsolatedPython(ROOT / ".runs")
            replay_runtime.__enter__()
        except (OSError, ValueError, ImportError, RuntimeError) as exc:
            replay_unavailable = str(exc)
            replay_runtime = None
    structural = evaluate(plan)
    if resume and replay_runtime is not None:
        for row in previous:
            errors = replay_runtime.check(project_snapshot([row]))
            if errors:
                raise ValueError(f"续跑前课回放未通过：{row['id']}：{errors}")
            replay_passed += 1
    if resume and subject == "python" and cross and replay_runtime is None:
        raise ValueError(f"续跑需要可用的隔离回放环境：{replay_unavailable}")
    def checkpoint(complete, unresolved):
        save(folder / "draft-lessons.json", previous)
        save(folder / "audit.json", audits)
        final_audits = {a["batch"]: a for a in audits}
        expected = {f"lessons-{i + 1:03d}" for i in range(0, len(ordered), batch_size)}
        complete = bool(complete and ordered and not unresolved and structural.passed
                        and len(previous) == len(ordered) and expected == set(final_audits)
                        and all(not a["defects"] and a["review"]["score"] >= 85 and
                                all(f["severity"] == "minor" for f in a["review"]["findings"])
                                for a in final_audits.values()))
        if subject == "python":
            execution = "verified" if replay_runtime is not None and replay_passed == len(previous) else "unverified"
        else:
            execution = "unverified" if plan.request.environments else "not_applicable"
        save(folder / "report.json", dict(model=provider["model"], reviewer=(reviewer or provider)["model"],
             subject=subject, lessons=len(previous), complete=complete, unresolved=unresolved,
             minimum_review_score=min((a["review"]["score"] for a in final_audits.values()), default=None),
             structural_validation=structural.model_dump(mode="json"),
             execution=execution, replay_unavailable=replay_unavailable,
             release_approved=bool(complete and execution in ("verified", "not_applicable")
                 and reviewer and reviewer["model"] != provider["model"] and cross
                 and len(ordered) == SUBJECTS[subject][0] and plan.request.assessment.steps
                 and (folder / "GLOSSARY.md").is_file() and glossary_entries(previous))))

    salvaged = None
    if resume and resume_offset < len(ordered):
        name = f"lessons-{resume_offset + 1:03d}"
        salvaged = salvage_pending_batch(
            folder, name, ordered[resume_offset:resume_offset + batch_size], previous,
            first, subject, cross, replay_runtime, audits,
        )
        if salvaged is not None:
            audits.append(dict(batch=name, round=salvaged["attempt"], defects=[],
                               workspace_corrections=[], review=salvaged["review"]))
            for row in salvaged["content"]["lessons"]:
                index = len(previous) + 1
                sections = [f"# 第{index}课 {nodes[row['id']].title}"]
                for field, label in zip(FIELDS, LABELS):
                    if field == "demo" and row.get("workspace") and not project_errors(row, previous):
                        sections.append(render_workspace(row, previous))
                    sections.append(f"## {label}\n\n{row[field]}")
                sections.append("## 术语\n\n" + "\n\n".join(
                    f"**{term['name']}**：{term['meaning'].rstrip('。')}。用途：{term['purpose'].rstrip('。')}。例：{term['example']}"
                    for term in row["terms"]))
                (folder / f"lesson-{index:03d}.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")
                previous.append(row)
                if replay_runtime is not None:
                    replay_passed += 1
            resume_offset += len(salvaged["content"]["lessons"])
            checkpoint(False, ["pending"])
            print(f"采纳已复核的待定批次 {name}（review-{salvaged['attempt']}，{len(previous)} 课）", flush=True)
    if resume and resume_offset < len(ordered):
        # Prompt rules may have changed since the failed batch was cached.  Keep
        # its old responses for audit, but regenerate it with the current rules
        # instead of tripping the cache configuration guard.
        archive = folder / "previous-attempts"
        archive.mkdir(exist_ok=True)
        for offset in range(resume_offset, len(ordered), batch_size):
            name = f"lessons-{offset + 1:03d}"
            for item in folder.glob(f"{name}*.json"):
                target = archive / item.name
                if target.exists():
                    target.unlink()
                item.replace(target)
    if not structural.passed:
        checkpoint(False, ["structure"])
        raise ValueError(structural.findings)
    for offset in range(resume_offset, len(ordered), batch_size):
        batch = ordered[offset:offset + batch_size]
        name = f"lessons-{offset + 1:03d}"
        checkpoint(False, [name])
        context = previous if len(previous) <= 3 else [
            {k: row[k] for k in ("id", "objective", "result")} for row in previous[:-2]
        ] + previous[-2:]
        if cross and subject != "english":
            context = [dict(课号=i, 已学=r["objective"], 成果=r["result"],
                            原练习=nodes[r["id"]].practice,
                            术语=[t["name"] for t in r["terms"]])
                       for i, r in enumerate(previous, 1)]
            if context:
                context[-1]["上课示范"] = previous[-1]["demo"]
            context.append({"课程状态": _python_state(previous) if subject == "python" else {
                "已生成课数": len(previous),
                "最近成果": previous[-1]["result"] if previous else "",
                "当前代码来源": "下一课必须从上一课成果继续，不能凭空改换学习对象",
            }})
        prompt = (
            "为初学者编写可直接阅读的中文课程课件。严格按计划ID及顺序输出。每课必须完整具体，"
            "包含操作材料的实际文本、代码或数据，准确结果和不同输入的独立练习及答案。"
            "术语首次出现即白话解释，切勿假设已有文件、教程或工具。此前课程只简短回忆，"
            "不要引入未经教授的高阶内容。Python只使用本地数据，不执行网络操作。"
            "严格保留 planned 中的文件名、操作对象、练习条件和成果，不得另造文件夹、改用其他脚本名、另教未安排的命令或把后续课内容提前。"
            "若 planned.practice 只写“用第N课练习的……”而未重述输入数据，必须先在 previous 或已生成课时中"
            "找到那课练习的具体材料并原样使用；不得自行换成不同行数、不同内容的数据。"
            "练习的输入数据、逐行推算结果与 solution 输出必须与 planned.practice 明确写出的预期一致。"
            "每课用约800至1400个中文字（数学公式及代码另计）。"
            "Python代码块必须使用ASCII半角引号和可执行语法，禁止中文弯引号、伪代码或把终端输出当作代码。"
            "首课在资源管理器中进入webtool后，另存为对话框的文件名必须是main.py；"
            "即使planned或历史草稿写成webtool\\main.py，也必须按真实操作契约纠正为main.py。"
            + PLANNED_CONTRACT_RULE +
            "输出JSON对象lessons数组，各元素有id和以下字符串字段："
            + ",".join(FIELDS) +
            "，另有terms数组，每项含name、meaning、purpose、example、aliases(字符串列表)、misconception。"
            "在cross模式下每个lesson还必须有workspace对象，至少包含input、text、stdout、report。"
            "如果demo需要展示两种或更多输入材料，workspace必须额外提供variants数组；"
            "每个variant含唯一id、input、text、stdout、report，并且demo中提到的每种材料都必须对应一个variant。"
            "input是读取的英文.txt文件名，第1课为null；text是该文件的精确全文；stdout是运行完整示范后的精确终端输出；"
            "report是示范生成的report.txt精确全文，尚未生成报告时为null。"
            "所有教学环节写Markdown，代码块用标准Markdown围栏。"
            "\n" + json.dumps(dict(goal=plan.request.goal, assessment=plan.request.assessment.model_dump(),
                                    previous=context, lessons=[n.model_dump() for n in batch],
                                    next=[n.title for n in ordered[offset + len(batch):offset + len(batch) + 1]]),
                               ensure_ascii=False)
        )
        if guided:
            prompt += "\n遵守该学科实际教学规则：" + rules(subject, cross)
        if cross and subject == "python":
            prompt += (
                "\n每课必须有 workspace 对象，input 为读取文件的英文文件名（第1课为 null），"
                "text 为示范输入文件精确全文（第1课空串），stdout 为运行示范的精确终端输出，"
                "report 为生成的 report.txt 精确全文（未生成用 null）。换行、制表符用 JSON 转义，保留末尾换行。"
                "首课只使用资源管理器地址栏打开 PowerShell；不要写 cd、dir、ls 等目录命令，即使作为“如果路径不对”的备用办法也不要出现。"
                "终端输出围栏首行可以写 python main.py，但 workspace.stdout 只写程序自身输出，不含命令行。"
                "如果一课演示多个输入边界（例如无坏行和全是坏行），必须用variants为每种边界提供完整文本、输出和报告，"
                "不能只在demo里声称“系统准备了”却不给材料。每个demo中的总行数、有效行数和坏行号必须按workspace实际逐行计算后填写，"
                "不得凭记忆编写示例输出。"
                "系统在示范前插入准备输入文件的说明、换行和制表符图示及唯一的 PowerShell 精确写入命令。"
                "不要在正文自行编写 Set-Content、WriteAllText 或其他生成特殊空白文件的命令，避免重复或覆盖系统命令。"
                "遇到制表符时在正文使用 [Tab] 或 ⇥ 作为可视标记，并说明它代表真实 Tab，不要让学员输入字面量反斜杠和 t。"
                "第2课仍教手动建文件。特殊空白输入直接引用系统准备材料，练习优先使用容易手动输入的数据。"
                "每课 demo 最后一个 python 围栏必须是完整正确的 main.py，哪怕程序不变也给出，"
                "open 必须直接写出文件名和模式；保留已有功能与变量名。只有有新需求时才引入新结构。"
                "每课 demo 必须实际写出 ```python 围栏中的完整 main.py，不能只用文字描述操作；运行输出另用 ```text 围栏。"
                "即使 planned.demo 写“main.py 保持上一课完整代码不变”“不改核心逻辑”或“程序不变”，"
                "本课 demo 仍必须完整粘贴当前版本的 main.py 代码围栏，不能只写“保持不变”或省略代码；"
                "缺少完整 main.py 的课件会被判为材料不可用。"
                "整合、演练、边界测试类复习课（introduces 为 [] 且 planned 不改程序）必须逐字沿用上一课最终的 "
                "main.py，不得为了迎合输出描述改写任何历史语句；如果上一课程序在坏行列表为空时终端打印“坏行行号：”"
                "（冒号后为空串），本课 workspace.stdout 就如实写“坏行行号：”加换行，只有 report.txt 写“坏行行号：无”；"
                "同理，demo 与 workspace.stdout 必须按该既有程序真实输出描述，不能擅自给终端补“无”。"
                "planned.practice/evidence 要求的每一个动作（例如“临时把陌生文件改名为 data.txt 运行并恢复原文件名”）"
                "都必须在 practice 中写出具体可执行的步骤与核对点，不能只给出一份新数据而省略流程动作。"
                "objective 只写本课真正完成的动作与可观察结果（例如新建并保存 main.py、运行 python main.py 看到输出），"
                "不写宽泛素养目标，不写入本课示范没有实际使用的概念；首课示范只有 print 时，"
                "objective 和 terms 都不得出现“变量”“赋值”，等到 planned 中真正出现赋值语句的课再引入。"
                "不得新增 planned 没有的命令、函数、参数或验证步骤（如 python -c、repr、len、find 等）；"
                "planned.practice 没有要求的验证不要自创，按 planned 原样保留练习条件。"
                "课末恢复示范文件和程序，以此状态继续。下一课的成果不能提前做完。"
                "新术语数量以解释完整为准。prior 和 next 用白话，不要提前罗列生词。"
                "正文使用变量、赋值、缩进、条件、循环、函数、列表、字典这些概念时，"
                "若前课terms尚未定义，当课terms必须给出标准词的完整条目（复合词如“行号变量”同样触发“变量”）。"
                "下列写法只能在指定课或之后出现，其余高级结构暂不使用：" + json.dumps(first, ensure_ascii=False)
                + "\n若 planned.demo 首次使用尚未教过的组合写法（例如生成器表达式 (str(x) for x in bad)、join、推导式等），"
                "必须在 explanation 与当课 terms 中把它逐部分拆开用白话解释：每个符号、关键字和括号各做什么，为什么这样写能得到该结果，"
                "并说明它和已学过的 for 循环有什么关系；不能只贴出代码不解释，否则评审判为跳步。"
                "若 planned.practice 要求比较改写前后的两个版本，practice 必须给出让两个版本同时存在的完整可执行步骤："
                "先明确把改写前的完整代码另存为哪个文件名（或如何从上一课课件恢复），再分别在哪个文件名上运行、各应看到什么输出、如何核对两次结果一致；"
                "例如先把上一课改写前的完整代码另存为 main_old.py，再让 main.py 保持本课改写后的 with 版本，分别运行 python main_old.py 与 python main.py 比较 report.txt。"
                "不得要求学员在只剩一个文件的情况下凭空比较，solution 要写出两个版本的核对结果。"
            )
        if reviewer:
            prompt += ("\n针对试讲中发现的问题，优先执行以下要求：" + PAIRED_RULES[subject] +
                       "\n" + PLANNED_CONTRACT_RULE +
                       "先完整演示，再让学习者模仿，最后换情境独立完成。练习答案只能出现在solution。"
                       "避免重复同一段操作。每课收录所有实际引入的新术语。"
                       "每个字段只写教学内容，不写字段名。JSON字符串内换行及双引号须转义。")
            if not (folder / f"{name}.json").exists() or (folder / f"{name}-scope.json").exists():
                save(folder / f"{name}-scope.json", [n.id for n in batch])
                prompt += ("\nprevious 仅为背景，严禁将历史课件输出。只返回这些 ID，顺序不变：" +
                           ", ".join(n.id for n in batch))
        limit = min(24000, len(batch) * 5500 + 2000)
        content = query(folder, name, prompt, provider, limit)
        for attempt in range(4):
            if cross:
                content = select_current(content, batch, previous)
            defects = check_batch(content, batch, previous)
            if (cross or (folder / f"{name}-scope.json").exists()) and not defects:
                defects.extend(batch_material_errors(
                    subject, content["lessons"], previous, first, workspaces=cross,
                    planned=[n.model_dump() for n in batch],
                ))
            workspace_corrections = []
            if replay_runtime is not None and not defects:
                workspace_corrections = canonicalize_workspace(content["lessons"], replay_runtime)
                if workspace_corrections:
                    save(folder / f"{name}-workspace-corrections-{attempt}.json", workspace_corrections)
                defects.extend(batch_material_errors(
                    subject, content["lessons"], previous, first, workspaces=cross,
                    planned=[n.model_dump() for n in batch],
                ))
            if replay_runtime is not None and not defects:
                for replay_row in content.get("lessons", []):
                    replay_errors = replay_runtime.check(project_snapshot([replay_row]))
                    defects.extend(f"{replay_row['id']} 回放失败：{error}" for error in replay_errors)
            verified = (workspace_verification(content.get("lessons", []), replay_runtime)
                        if replay_runtime is not None else None)
            review = review_batch(folder, f"{name}-review-{attempt}", plan.request.goal, batch, context,
                                  content, reviewer or provider, bool(reviewer), verified=verified)
            blockers = [f for f in review["findings"] if not isinstance(f, dict) or f.get("severity") != "minor"]
            audits.append(dict(batch=name, round=attempt, defects=defects,
                               workspace_corrections=workspace_corrections, review=review))
            if not defects and not blockers and review["score"] >= 85:
                break
            if attempt == 3:
                save(folder / f"{name}-rejected.json", content)
                checkpoint(False, [name])
                raise ValueError(f"待修订，禁止发布：{name}，已通过 {len(previous)} 课")
            repair_prompt = (prompt + "\n依据完整审查意见修订原稿，保留已正确内容：\n" +
                             json.dumps(dict(draft=content, defects=defects, review=review), ensure_ascii=False))
            if defects:
                repair_prompt += (
                    "\n以上 defects 是硬性缺陷，必须逐条修复并在修订稿中体现。"
                    "若某条为“正文首次使用术语X但当前课及前课没有名词定义”，必须在当课 terms 新增一条 "
                    "name 为 X 的完整术语条目（含 meaning、purpose、example、aliases、misconception），"
                    "或者把 X 从本课所有字段（含标题、小标题、示范和练习）中彻底删除；只改解释或只改标题不算修复。"
                "其他结构、目录、文件名、代码、输入输出类缺陷按缺陷原文逐条改正。保留其余已通过内容。"
            )
            if any("完整的 main.py" in str(item) or "完整的main.py" in str(item) for item in defects):
                repair_prompt += (
                    "\n本次存在“示范必须给出完整的 main.py”类缺失：必须在对应课的 demo 末尾补上"
                    "围栏为 ```python 的完整 main.py 代码（保留上一课全部功能与变量名），"
                    "即使 planned 写“不改”或“保持不变”也不能省略；只补代码不要改动已正确的练习数据与输出。"
                )
            repair_prompt += (
                "\n修订必须守住 planned 基线：如果某条审查意见要求新增 planned 未安排的概念、代码、命令或函数"
                "（例如在首课加 name = 'webtool' 变量或加 python -c、repr 等检查），不要采纳；"
                "应保留或恢复 planned.demo、planned.practice 的原定动作与数据，只修正事实、代码、格式、材料类真实错误。"
                "若审查指出练习的输入数据与预期输出矛盾，且 planned.practice 已明确写出预期输出或坏行号，"
                "必须修改练习输入数据（例如改某行内容、空行或含 Tab）使逐行推算命中 planned 的预期，"
                "绝不允许修改 planned 明确写出的预期数字或输出来迁就错误数据。"
                "复习、演练或边界测试课（planned.introduces 为空且不改程序）必须保持上一课最终 main.py 逐字不变："
                "若审查意见要求改动终端 print 等历史代码，而本课只换输入/做演练，则拒绝该改码建议，"
                "改为保留历史代码并让 demo、workspace.stdout 与它的真实输出一致（空坏行时终端“坏行行号：”为空、"
                "report.txt 为“坏行行号：无”）。同时补齐 planned.practice/evidence 中每个动作，"
                "例如临时把陌生文件改名为 data.txt 运行、核对后再恢复原文件名，不能只换数据。"
                "objective 必须与本课实际示范一致，不得声称教授了示范里没有用到的概念。"
                "\n必须逐条处理本轮审查中的全部 blocking 意见（一条都不能跳过），并同步处理 minor 中属于事实或材料"
                "不一致的问题。修改完成后，必须用你给出的输入数据逐行推演示范与练习程序的真实输出："
                "练习 solution 给出的输入文本中，每一行（包括空行、仅空白行、制表符行）经过当课程序处理后的结果，"
                "必须与练习要求、planned.practice 的条件、答案说明与预期输出逐项一致，不能漏算或多算任何行号；"
                "涉及代码改写的课，必须说明改写前后的变量初值与自增逻辑，不能写出与实际执行相反的解释。"
                "只返回修订后的完整课件（或修订字段），不要只解释你打算怎么改。"
            )
            if reviewer and not defects:
                patch = query(folder, f"{name}-repair-{attempt + 1}", repair_prompt +
                              '\n只返回有修改的字段，按原课号输出{"lessons":[{"id":"cap.1","demo":"完整新示范"}]}。'
                              '不要复述不变字段。字段值是修订后的完整值，不得省略。', provider, limit)
                content = apply_corrections(content, patch)
            else:
                content = query(folder, f"{name}-repair-{attempt + 1}", repair_prompt, provider, limit)
        for row in content["lessons"]:
            index = len(previous) + 1
            sections = [f"# 第{index}课 {nodes[row['id']].title}"]
            for field, label in zip(FIELDS, LABELS):
                if field == "demo" and row.get("workspace") and not project_errors(row, previous):
                    sections.append(render_workspace(row, previous))
                sections.append(f"## {label}\n\n{row[field]}")
            sections.append("## 术语\n\n" + "\n\n".join(
                f"**{term['name']}**：{term['meaning'].rstrip('。')}。用途：{term['purpose'].rstrip('。')}。例：{term['example']}"
                for term in row["terms"]))
            (folder / f"lesson-{index:03d}.md").write_text("\n\n".join(sections) + "\n", encoding="utf-8")
            previous.append(row)
            if replay_runtime is not None:
                replay_passed += 1
        checkpoint(False, ["pending"])
    glossary = glossary_entries(previous)
    save(folder / "glossary.json", glossary)
    (folder / "GLOSSARY.md").write_text(render_glossary(glossary), encoding="utf-8")
    checkpoint(True, [])
    if replay_runtime is not None:
        replay_runtime.__exit__(None, None, None)


def apply_corrections(content, patch):
    rows = {row["id"]: dict(row) for row in content["lessons"]}
    changed = set()
    for update in patch["lessons"]:
        key = update["id"]
        if key not in rows or key in changed:
            raise ValueError(f"unexpected correction for {key}")
        changed.add(key)
        rows[key].update({k: v for k, v in update.items() if k in (*FIELDS, "terms", "workspace")})
    return {"lessons": list(rows.values())}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", choices=[MODEL, QWEN], required=True)
    parser.add_argument("--real", action="store_true")
    parser.add_argument("--subject", choices=SUBJECTS)
    parser.add_argument("--run", type=int, choices=[1, 2])
    parser.add_argument("--phase", choices=["outline", "course"], default="course")
    parser.add_argument("--revision", choices=["initial", "guided", "paired", "cross"], default="cross")
    parser.add_argument("--output-root", type=Path,
                        help="override the sample output directory for an isolated run")
    parser.add_argument("--reuse-plan", type=Path, help="validated same-author run directory for a material regression")
    parser.add_argument("--resume", action="store_true",
                        help="continue a course run from its accepted batch checkpoint in --output-root")
    args = parser.parse_args()
    if args.reuse_plan and (not args.subject or not args.run or not args.output_root):
        parser.error("--reuse-plan requires a single subject, run and a separate output root")
    if args.resume and (not args.subject or not args.run or not args.output_root):
        parser.error("--resume requires a single subject, run and output root")
    if args.resume and args.reuse_plan:
        parser.error("--resume and --reuse-plan cannot be combined")
    provider = load_provider(ROOT.parent / "lore-desktop/data/local/settings.json", args.model) if args.real else {"model": args.model}
    reviewer = None
    cross = args.revision == "cross"
    if cross or args.revision == "paired":
        review_model = cross_reviewer(args.model) if cross else MODEL
        reviewer = load_provider(ROOT.parent / "lore-desktop/data/local/settings.json", review_model) if args.real else {"model": review_model}
    failures = []
    for run in ([args.run] if args.run else [1, 2]):
        for subject in ([args.subject] if args.subject else ("english", "python", "math")):
            root = args.output_root or (ROOT / ".runs/samples")
            if args.revision == "guided":
                root = args.output_root or (ROOT / ".runs/samples-guided")
            elif reviewer:
                root = args.output_root or (ROOT / f".runs/samples-{args.revision}")
            folder = directory(root, args.model, subject, run)
            folder.mkdir(parents=True, exist_ok=True)
            try:
                if args.resume:
                    from lore_curriculum.schemas import CurriculumPlan
                    plan = normalize_plan(CurriculumPlan.model_validate(read(folder / "plan.json")))
                elif args.reuse_plan:
                    if args.reuse_plan.resolve() == folder.resolve():
                        parser.error("output must be separate from the original course")
                    plan = reuse_plan(args.reuse_plan, args.model, subject)
                    save(folder / "plan.json", plan.model_dump(mode="json"))
                else:
                    plan = outline(folder, subject, provider, args.revision != "initial", bool(reviewer), cross, reviewer)
                if args.phase == "course":
                    generate_course(folder, subject, plan, provider, 3 if run == 1 else 1,
                                    args.revision != "initial", reviewer, cross, resume=args.resume)
            except (ValueError, RuntimeError, KeyError, TypeError) as error:
                failures.append(f"{subject}/{run}: {error}")
                save(folder / "failure.json", dict(model=args.model, subject=subject, run=run, error=str(error)))
                print(failures[-1], flush=True)
    if failures:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
