"""Isolated deterministic proposals for offline engine and UI tests."""
from __future__ import annotations


# Dedicated two-lesson scenarios exercise distinct teaching and grading paths.
# The general network fixture remains stable for existing regression tests.
SCENARIOS = {
    "math": {
        "goal": "用2节课学习数学一次方程",
        "subject": "一次方程求解",
        "environment": "纸笔或计算器",
        "deliverable": "独立求解一次方程并代入验证",
        "lessons": [
            ("移项保持等式", "求 x+a=b 中的 x", "x+3=8", "5"),
            ("系数与代入验证", "求 ax+b=c 中的 x", "2x+3=11", "4"),
        ],
        "explain": "等式两端执行相同的加减乘除运算可以保持相等（除数不得为零）。先在两边减去常数项，如果未知数还有系数，再在两边除以系数，最后代入原等式核对两边数值。",
        "examples": [
            "例如 x+7=10，两边同时减去七，得到 x=3。将三代入左式，得到十，与右式相等。检查等式是否成立，能够及时发现移项时的符号错误。",
            "例如 3x+2=17，先在两边减去二，得到 3x=15，再同时除以三得到 x=5。代入左式计算三乘五加二，与右式的十七相等。",
        ],
        "quick": ("移项时两边应该如何操作？", ["同时减去同一数", "只减左边"], 0, "等式要求两边保持相等。"),
        "challenge": ("验证 x=2 是否为 4x+1=9 的解，应做什么？", ["只看系数", "代入原式"], 1, "代入后两边都是九。"),
        "assessment": ("5x+4=19", "3", "两边减四再除以五，代入得到十九。"),
    },
    "language": {
        "goal": "用2节课学习旅行英语问路",
        "subject": "旅行英语问路",
        "environment": "旅行情景对话",
        "deliverable": "理解路线指示并礼貌问路",
        "lessons": [
            ("辨认左转与右转", "根据英文指令确定转向", "Turn right.", "right"),
            ("理解连续路线", "按顺序确定最后一次转向", "Turn right, then turn left.", "left"),
        ],
        "explain": "在英文问路场景中，可以用 Excuse me, how can I get to the station? 开始提问。Turn left 表示左转，turn right 表示右转，then 表达下一步的顺序。听完后按指令先后顺序复述路线。",
        "examples": [
            "例如路人说 Turn left at the corner. 这里的 left 对应左边，at the corner 指示在街角进行转向。可以回答 Thank you 来结束对话，再按照指示行动。",
            "例如路人说 Go straight, then turn right. 首先沿原道路直行，接着右转。复述时应保留动作的原有顺序，如 Straight, then right, thank you.",
        ],
        "quick": ("Turn left 表示什么？", ["左转", "右转"], 0, "left 代表左边。"),
        "challenge": ("Turn left, then turn right 最后的动作是什么？", ["左转", "右转"], 1, "then 之后是下一步。"),
        "assessment": ("Excuse me, how can I get to the hotel?\nGo straight, then turn left.", "直行后左转", "礼貌问路，按原顺序说明两个动作。"),
    },
    "data": {
        "goal": "用2节课学习CSV销售数据统计",
        "subject": "CSV 销售数据统计",
        "environment": "表格工具",
        "deliverable": "独立汇总销售数据并核对结果",
        "lessons": [
            ("识别列与数据行", "统计不含表头的数据行数", "item,amount\nA,12\nB,8\nC,5", "3"),
            ("按列汇总金额", "计算 amount 列金额总和", "item,amount\nD,7\nE,11", "18"),
        ],
        "explain": "CSV 是以逗号分隔字段的文本表格。首行通常是字段名称，后面的各行记录实际数据。统计记录时排除表头，汇总时只读取指定的数值字段，逐行累加并核对原始记录。",
        "examples": [
            "例如 CSV 表头是 item,amount，后续只有 A,6 和 B,9 两条数据记录。表头确定了字段名称，它不属于销售记录，因此数据行数是二。",
            "例如表格中 amount 列有四、六和九三个数，先确认数值都来自同一列，再逐个相加得到十九。最后与原始表中的三条记录核对，避免少算或重复计算。",
        ],
        "quick": ("计算数据行数时应如何处理表头？", ["排除表头", "计入表头"], 0, "表头只描述字段名称。"),
        "challenge": ("amount 列为 2、9 和 4，汇总结果是什么？", ["13", "15"], 1, "三个金额应逐个相加。"),
        "assessment": ("item,amount\nF,10\nG,15\nH,4", "29", "汇总十、十五、四，核对三行数据。"),
    },
}


def scenario_fixture(role: str, data: dict) -> dict | None:
    if role == "contract":
        scenario = next((s for s in SCENARIOS.values() if s["goal"] == data.get("goal")), None)
        if scenario:
            return dict(subject=scenario["subject"], level=data["level"], environment=scenario["environment"],
                        deliverable=scenario["deliverable"], must_have=[lesson[1] for lesson in scenario["lessons"]],
                        acceptance=["给出结果并说明核对过程"], lessons=2)
        return None
    contract = data.get("contract")
    scope = data.get("scope")
    contract_subject = contract.get("subject") if isinstance(contract, dict) else getattr(contract, "subject", None)
    lesson_title = scope["lesson"].get("title") if scope else None
    domain = next((key for key, s in SCENARIOS.items()
                   if contract and contract_subject == s["subject"]
                   or scope and scope["lesson"]["teaches"][0].startswith(f"fixture.{key}.")
                   or scope and lesson_title in [lesson[0] for lesson in s["lessons"]]), None)
    if domain is None:
        return None
    scenario = SCENARIOS[domain]
    if role in ("project", "discipline", "teaching"):
        return {"capabilities": [
            dict(name=title, prerequisites=[scenario["lessons"][i-1][0]] if i else [],
                 evidence=goal, transfer="使用另一组输入", kind="procedure")
            for i, (title, goal, _, _) in enumerate(scenario["lessons"])]}
    if role == "reverse_assess":
        return dict(task=scenario["deliverable"], evidence="提交最终结果并说明核对步骤",
                    failure="结果错误、缺少核对步骤或无法解释依据",
                    checks=[dict(key="check.rule", action="说明本课的核心规则并指出常见错误",
                                 evidence="解释准确，能指出一个常见错误", final=False),
                            dict(key="check.process", action="按规则逐步完成一次迁移练习",
                                 evidence="步骤完整，每一步结果可核对", final=False),
                            dict(key="check.final", action=scenario["deliverable"],
                                 evidence="结果与核对说明和评分要点一致", final=True)])
    if role == "reverse_outline":
        titles = [lesson[0] for lesson in scenario["lessons"]]
        count = len(titles)
        lessons = []
        for i in range(1, count + 1):
            title = titles[i - 1] if i <= len(titles) else f"综合应用 {i}"
            assessed = (["check.rule", "check.process", "check.final"] if count == 1 else
                        ["check.rule", "check.process"] if i == 1 else
                        ["check.final"] if i == count else [])
            lessons.append(dict(n=i, title=title, requires=[max(1, i - 1)] if i > 1 else [],
                                stage="阶段1", demo=f"演示第 {i} 课的{title}",
                                practice=f"独立完成{title}的迁移练习",
                                evidence=f"提交{title}的结果并说明依据",
                                recover=f"回看{title}的规则并重新核对输入",
                                assesses=assessed, terms=["rule"] if i == 1 else [],
                                environment=f"env{i}" if count > 2 else "local"))
        environments = [dict(key="local", name="本地练习环境", kind="generic",
                             purpose="完成本课迁移练习", setup=["准备纸笔或本地文本编辑器"],
                             verify=["能写下每一步结果"], cleanup=["保存练习记录"],
                             recover=["重新阅读本课规则"])]
        if count > 2:
            environments = [dict(key=f"env{i}", name=f"第 {i} 课练习环境", kind="generic",
                                 purpose=f"完成第 {i} 课迁移练习", setup=[f"准备第 {i} 课练习材料"],
                                 verify=["能写下每一步结果"], cleanup=["保存练习记录"],
                                 recover=["重新阅读本课规则"]) for i in range(1, count + 1)]
        return dict(lessons=lessons,
                    terms=[dict(key="rule", term="核心规则", aliases=[], meaning="本课用来判断和核对结果的基本规则",
                                purpose="保证每一步结果可以核对", example="按规则逐步处理输入",
                                misconception="凭感觉跳过核对")],
                    environments=environments)
    if role == "reverse_review":
        return {"findings": []}
    if role == "plan":
        ids = [f"fixture.{domain}.{i}" for i in range(1, 3)]
        cards = [dict(id=ids[i], name=title, requires=ids[:i], evidence=goal, transfer="更换输入材料",
                      kind="procedure", verification="exact_result", covers=[i + 1])
                 for i, (title, goal, _, _) in enumerate(scenario["lessons"])]
        lessons = [dict(title=title, teaches=[ids[i]], goal=goal)
                   for i, (title, goal, _, _) in enumerate(scenario["lessons"])]
        return dict(project=dict(files=[], interfaces=[], formats=[]), capabilities=cards,
                    milestones=[dict(id=f"stage.{domain}", deliverable=scenario["deliverable"],
                                     evidence=["提供结果", "说明核对步骤"], variant="使用新的输入", lessons=lessons)],
                    final_checks=[1, 2])
    if role == "review":
        return {"findings": []}
    if role == "lab_files":
        return {"files": {}}
    row = scope["lesson"]
    i = row["sequence"] - 1
    title, goal, sample, expected = scenario["lessons"][i]
    if role in ("explain", "example"):
        return dict(title=title if role == "explain" else "步骤与示例",
                    body=scenario["explain"] if role == "explain" else scenario["examples"][i], uses=row["teaches"])

    def choice(entry):
        question, options, correct, why = entry
        return dict(question=question, options=options, correct=correct, why=why, hint="根据本课的规则判断。")

    variant, answer, explanation = scenario["assessment"]
    return dict(quick=choice(scenario["quick"]),
                apply=dict(instruction=goal + "。", fixture=sample,
                           outputs=[dict(name="结果", meaning="按题目要求填写唯一结果。", value=expected)],
                           hint="按照本课示例逐步处理。", explanation=f"按题目规则处理输入，结果为 {expected}。"),
                challenge=choice(scenario["challenge"]),
                assessment=dict(instruction=scenario["deliverable"] + "。给出结果并说明核对步骤。",
                                fixture=variant, expected=answer, hint="先列出每个步骤。", explanation=explanation)
                if row["checkpoint"] else None)


def fixture(role: str, data: dict) -> dict:
    scenario = scenario_fixture(role, data)
    if scenario is not None:
        return scenario
    if role == "contract":
        return dict(subject="网络原理入门", level=data["level"], environment="浏览器开发者工具",
                    deliverable="完成请求诊断记录", must_have=["定位网络请求"], acceptance=["解释诊断证据"])
    if role in ("project", "discipline", "teaching"):
        return {"capabilities": [dict(name="定位请求", prerequisites=[], evidence="指出请求方法", transfer="更换页面")]}
    if role == "reverse_assess":
        return dict(task="分析陌生请求列表并完成请求诊断记录",
                    evidence="提交请求记录统计结果与诊断说明",
                    failure="统计错误、混淆请求方法或缺少诊断依据",
                    checks=[dict(key="check.method", action="指出每条记录使用的请求方法",
                                 evidence="能根据方法列辨认 GET 与 POST", final=False),
                            dict(key="check.count", action="按请求方法筛选并统计数量",
                                 evidence="筛选结果与原始记录逐条核对一致", final=False),
                            dict(key="check.diagnose", action="完成请求诊断记录",
                                 evidence="正确判断请求方法并统计请求数量", final=True)])
    if role == "reverse_outline":
        contract = data["contract"]
        count = contract.get("lessons") if isinstance(contract, dict) else contract.lessons
        lessons = []
        for i in range(1, count + 1):
            title = f"辨认请求记录 {i}"
            stage = f"阶段{i}" if count <= 2 else f"阶段{(i - 1) // 5 + 1}"
            assessed = (["check.method", "check.count", "check.diagnose"] if count == 1 else
                        ["check.method", "check.count"] if i == 1 else
                        ["check.diagnose"] if i == count else [])
            lessons.append(dict(n=i, title=title, requires=[max(1, i - 1)] if i > 1 else [],
                                stage=stage, demo=f"第 {i} 课：在浏览器网络面板中找到并核对{title}",
                                practice=f"第 {i} 课：根据方法列筛选并统计{title}的请求数量",
                                evidence="指出请求方法并给出准确的请求数量",
                                recover="回看请求方法的含义并重新核对列表",
                                assesses=assessed, terms=["request"] if i == 1 else [],
                                environment="browser"))
        return dict(lessons=lessons,
                    terms=[dict(key="request", term="请求方法", aliases=["方法列"],
                                meaning="服务器处理请求所用的方式", purpose="帮助辨认 GET 与 POST",
                                example="GET 读取，POST 提交", misconception="把状态码当成请求方法")],
                    environments=[dict(key="browser", name="浏览器开发者工具", kind="web_lab",
                                       purpose="观察并筛选网络请求",
                                       setup=["打开浏览器开发者工具", "切换到网络面板"],
                                       verify=["刷新页面后能看到请求记录"],
                                       cleanup=["关闭开发者工具前保存记录"],
                                       recover=["重新打开网络面板并刷新页面"])])
    if role == "reverse_review":
        return {"findings": []}
    if role == "roadmap":
        return dict(project=dict(files=[], interfaces=[], formats=[]), final_checks=[1],
                    stages=[dict(deliverable=f"完成第 {i} 份诊断", evidence=["指出请求方法", "给出统计依据"],
                                 variant="更换请求列表", covers=[1])
                            for i in range(1, len(data["sizes"]) + 1)])
    if role == "stage_lessons":
        return dict(lessons=[dict(title=f"辨认请求记录 {i}", goal="在网络面板中辨认并统计请求",
                                  name=f"辨认请求记录 {i}", requires=[i - 1] if i > 1 else [],
                                  evidence="统计已发出的请求数", transfer="更换请求列表",
                                  kind="procedure", verification="exact_result", covers=[1])
                             for i in range(data["start"], data["start"] + data["size"])])
    if role == "plan":
        count = data["contract"].lessons
        cards, stages = [], []
        for i in range(1, count+1):
            name = f"辨认请求记录 {i}"
            cards.append(dict(id=f"request.{i}", name=name, requires=[f"request.{i-1}"] if i > 1 else [],
                              evidence="统计已发出的请求数", transfer="更换请求列表",
                              kind="procedure", verification="exact_result", covers=[1]))
            lesson = dict(title=name, teaches=[f"request.{i}"], goal="在网络面板中辨认并统计请求")
            if (i - 1) % 5 == 0 or count == 2:
                stages.append(dict(id=f"stage.{i}", deliverable="分析陌生请求列表", evidence=["指出请求方法", "给出统计依据"],
                                   variant="改变请求方法和数量", lessons=[]))
            stages[-1]["lessons"].append(lesson)
        return dict(project=dict(files=[], interfaces=[], formats=[]), capabilities=cards, milestones=stages,
                    final_checks=[1])
    if role == "review":
        return {"findings": []}
    if role == "lab_files":
        return {"files": {}}
    row = data["scope"]["lesson"]
    if role in ("explain", "example"):
        return dict(title="观察网络请求" if role == "explain" else "筛选并核对请求",
                    body=("浏览器向服务器发出请求，网络面板会为每一次访问保留一条记录。先打开开发者工具，选中网络面板，刷新页面。在方法列中找到 GET，不要把状态码当成请求方法。"
                          if role == "explain" else
                          "假设刷新后面板出现 GET、POST、POST 三条记录。只想知道读取请求的次数，先找到方法列，再筛选 GET，屏幕上应该只剩一条。取消筛选，检查记录能否恢复。"),
                    uses=row["teaches"])
    quick = dict(question="要按 GET 筛选，应看哪一列？", options=["方法", "状态码"], correct=0,
                 hint="想想 GET 表达的动作。", why="GET 是请求方法。")
    apply = dict(instruction="统计 GET 请求。", fixture="GET\nPOST\nGET",
                 outputs=[dict(name="GET 数量", meaning="GET 记录的数量，整数。", value="2")],
                 hint="每行是一条记录。", explanation="首尾两行符合条件。", sample_code="print(['GET','POST','GET'].count('GET'))")
    if "repair" in data:
        # Activity repairs must make a real edit: the engine rejects a revision
        # that returns the flagged field unchanged.
        apply["instruction"] = apply["instruction"] + "（按复核意见修订）"
        apply["hint"] = apply["hint"] + " 修订后重新核对答案。"
    return dict(quick=quick, apply=apply,
                challenge=dict(question="没有任何记录时有几个 GET？", options=["1", "0"], correct=1,
                               hint="先看记录总数。", why="没有请求。"),
                assessment=dict(instruction="统计 GET 请求并说明依据。", fixture="POST\nGET",
                                expected="1", hint="每行是一条记录。", explanation="仅第二行是 GET。",
                                sample_code="") if row["checkpoint"] else None)
