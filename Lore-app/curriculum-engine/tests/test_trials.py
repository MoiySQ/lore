from __future__ import annotations

import json

import pytest

from cost_ledger import CostLedger
import real_model


def test_outline_does_not_promote_disconnected_lessons_to_goals():
    from sample_courses import outline_contract_errors
    raw = dict(lessons=[dict(n=1, requires=[]), dict(n=2, requires=[]), dict(n=3, requires=[1])],
               final_capabilities=["cap.3"],
               assessment_requirements=[dict(id="requirement.1", action="写报告", evidence="可读")],
               assessment_steps=[dict(id="end", capability="cap.3", action="写报告", evidence="可读",
                                      covers=["requirement.1"])])
    assert any("cap.2" in error for error in outline_contract_errors(raw))
    raw["lessons"][2]["requires"].append(2)
    assert not outline_contract_errors(raw)
    raw["final_capabilities"] = []
    assert outline_contract_errors(raw)


def test_outline_contract_rejects_assessment_owner_after_its_prerequisites():
    from sample_courses import outline_contract_errors

    raw = {
        "lessons": [
            {"n": 1, "requires": []},
            {"n": 2, "requires": [1]},
            {"n": 3, "requires": [2]},
        ],
        "final_capabilities": ["cap.3"],
        "assessment_requirements": [
            {"id": "requirement.1", "action": "创建", "evidence": "文件存在"},
            {"id": "requirement.2", "action": "运行", "evidence": "看到输出"},
        ],
        "assessment_steps": [
            {
                "id": "step.late",
                "action": "运行",
                "evidence": "看到输出",
                "capability": "cap.3",
                "prerequisites": [],
                "covers": ["requirement.2"],
            },
            {
                "id": "step.early",
                "action": "创建",
                "evidence": "文件存在",
                "capability": "cap.1",
                "prerequisites": [],
                "covers": ["requirement.1"],
            },
        ],
    }
    errors = outline_contract_errors(raw)
    assert any("前置能力完成前绑定 cap.3" in error for error in errors)


def test_review_interruption_does_not_leave_a_completed_run(tmp_path, monkeypatch):
    import sample_courses as samples
    from lore_curriculum import design
    from test_engine import node, request
    samples.save(tmp_path / "report.json", dict(complete=True, release_approved=True))
    def response(folder, name, prompt, provider, limit):
        if "review" in name:
            return {"score": 95, "findings": [{"id": "a", "evidence": "漏讲", "fix": "["}]}
        return {"lessons": [{"id": "a", "terms": [], **dict.fromkeys(samples.FIELDS, "a")}]}
    monkeypatch.setattr(samples, "query", response)
    with pytest.raises(samples.ReviewValidationError):
        samples.generate_course(tmp_path, "math", design(request(node("a"))), {"model": real_model.MODEL}, 1)
    report = samples.read(tmp_path / "report.json")
    assert not report["complete"] and not report["release_approved"] and report["unresolved"]


def test_structure_gates_distinguish_demonstration_from_preview_and_literal():
    from types import SimpleNamespace as Node
    from sample_courses import structure_first_use, material_errors
    first = structure_first_use([Node(demo='以后再学 continue。先不用 with open()，后面再学。'),
                                 Node(demo='print("continue") # continue'),
                                 Node(demo="使用for循环逐行读取，if条件成立时执行，遇到坏行就continue跳过")])
    assert first == {"for 循环": 3, "continue": 3, "if 条件": 3}
    problems = material_errors("python", {"id": "cap.1", "demo": "```python\r\nfor i in a:\r\n    continue\r\n```\r\n"}, first=first)
    assert any("提前使用continue" in p for p in problems)


@pytest.mark.parametrize("defined,used", [("变量", "赋值"), ("自变量", "变量"), ("l", "列表"),
                                           ("defaultdict", "字典"), ("undef", "variable")])
def test_unrelated_terms_cannot_satisfy_a_definition(defined, used):
    from sample_courses import material_errors
    assert material_errors("python", {"demo": "请使用" + used, "terms": [{"name": defined}]})


def test_preview_prior_and_exclusions_do_not_count_as_term_use():
    from sample_courses import material_errors
    row = dict(prior="只听过变量，未写过代码。", next="下一课用循环统计。",
               demo="本课不引入循环、格式化字符串或统计，只比较输出。保存variable_name。")
    assert not material_errors("python", row)
    assert material_errors("python", dict(row, practice="把变量写入文件。"))


def test_rejected_batch_cannot_seed_another_lesson_or_publish_markdown(monkeypatch, tmp_path):
    import sample_courses as samples
    from lore_curriculum import design
    from test_engine import node, request
    plan = design(request(node("a"), node("b", ["a"])))
    def response(folder, name, prompt, provider, limit):
        if "review" in name:
            return {"score": 50, "findings": [{"id": "a", "severity": "blocking", "evidence": "漏讲", "fix": "示范"}]}
        key = "a" if "001" in name else "b"
        return {"lessons": [{"id": key, "terms": [], **dict.fromkeys(samples.FIELDS, key)}]}
    monkeypatch.setattr(samples, "query", response)
    with pytest.raises(ValueError):
        samples.generate_course(tmp_path, "math", plan, {"model": real_model.MODEL}, 1)
    assert not list(tmp_path.glob("lesson-*.md"))
    report = samples.read(tmp_path / "report.json")
    assert not report["complete"] and report["lessons"] == 0 and report["unresolved"] == ["lessons-001"]


def test_model_can_return_multiple_evidence_strings():
    from sample_courses import text
    assert text(["甲", "乙"]) == "甲；乙"
    with pytest.raises(ValueError):
        text([{"unexpected": "甲"}])


def test_model_array_fields_are_normalized_at_the_response_boundary():
    from sample_courses import list_value
    assert list_value("Open, file, warning", split=True) == ["Open", "file", "warning"]
    assert list_value("本地示例数据") == ["本地示例数据"]
    assert list_value(["cap.1", 2], split=True) == ["cap.1", 2]


def test_outline_contract_rejects_untraceable_scalar_and_unknown_links():
    from sample_courses import outline_contract_errors
    raw = {
        "lessons": [{"n": 1, "covers": ["requirement.1"]}],
        "assessment_requirements": [{
            "id": "requirement.1", "action": "运行", "evidence": "看到输出",
            "resources": "电脑",
        }],
        "assessment_steps": [{
            "id": "step.1", "action": "运行", "evidence": "输出",
            "capability": "cap.9",
        }],
    }
    errors = outline_contract_errors(raw)
    assert any("resources" in item for item in errors)
    assert any("未知能力" in item for item in errors)


def test_outline_contract_rejects_mixed_semantic_ids_and_missing_step_coverage():
    from sample_courses import outline_contract_errors
    raw = {
        "lessons": [{"n": 1, "covers": ["requirement.1"]}],
        "assessment_requirements": [{
            "id": "requirement.1", "action": "运行", "evidence": "看到输出",
            "prerequisites": ["requirement.1"], "terms": ["cap.1"],
        }],
        "assessment_steps": [{
            "id": "step.1", "action": "运行", "evidence": "输出",
            "capability": "cap.1", "prerequisites": [],
            "resources": ["requirement.1"], "terms": ["cap.1"],
        }],
    }
    errors = outline_contract_errors(raw)
    assert any("prerequisites 必须是能力ID" in item for item in errors)
    assert any("terms 不能使用能力ID" in item for item in errors)
    assert any("resources 不能使用结构ID" in item for item in errors)


def test_outline_contract_requires_steps_to_cover_every_requirement():
    from sample_courses import outline_contract_errors
    raw = {
        "lessons": [{"n": 1, "covers": ["requirement.1", "requirement.2"]}],
        "assessment_requirements": [
            {"id": "requirement.1", "action": "创建", "evidence": "文件存在"},
            {"id": "requirement.2", "action": "运行", "evidence": "看到输出"},
        ],
        "assessment_steps": [{
            "id": "step.1", "action": "创建并运行", "evidence": "输出",
            "capability": "cap.1", "prerequisites": [], "covers": ["requirement.1"],
        }],
    }
    errors = outline_contract_errors(raw)
    assert any("未覆盖全部验收要求" in item for item in errors)


def test_outline_contract_rejects_undeclared_terms_resources_and_capabilities():
    from sample_courses import outline_contract_errors
    raw = {
        "lessons": [{"n": 1, "covers": ["requirement.1"]}],
        "assessment_requirements": [{
            "id": "requirement.1", "action": "运行", "evidence": "输出",
            "prerequisites": ["cap.9"], "resources": ["电脑"], "terms": ["终端"],
        }],
        "assessment_steps": [{
            "id": "step.1", "action": "运行", "evidence": "输出",
            "capability": "cap.1", "prerequisites": [], "resources": ["电脑"],
            "terms": ["终端"], "covers": ["requirement.1"],
        }],
    }
    errors = outline_contract_errors(raw)
    assert any("未知前置能力" in item for item in errors)
    assert any("resources 在资源声明前必须为空数组" in item for item in errors)
    assert any("terms 在术语声明前必须为空数组" in item for item in errors)


def test_outline_response_unwraps_repair_draft():
    from sample_courses import normalize_outline_response
    draft = {"assessment_requirements": [], "assessment_steps": [], "lessons": []}
    assert normalize_outline_response({"errors": [], "draft": draft}) is draft


def test_paid_call_blocks_model_substitution_and_keeps_unknown_charge(tmp_path, monkeypatch):
    ledger = CostLedger(tmp_path / "ledger.json")
    provider = {"model": real_model.MODEL}
    monkeypatch.setattr(real_model, "generate_json", lambda *a, **kw: (
        {"ok": True}, {"model": "another", "prompt_tokens": 14, "completion_tokens": 9}))
    with pytest.raises(RuntimeError, match="model"):
        real_model.paid_json(provider, "课程", ledger, "test", 200)
    assert ledger._read()["events"][0]["status"] == "reserved"


def test_run_names_and_model_cannot_share_cached_samples(tmp_path):
    from sample_courses import directory
    roots = {directory(tmp_path, m, subject, run)
             for m in [real_model.MODEL, real_model.QWEN]
             for subject in ["python", "math", "english"] for run in (1, 2)}
    assert len(roots) == 12
    assert all(r.parent.parent.parent == tmp_path for r in roots)


def test_repeat_calls_are_independent_and_resume_preserves_all_runs(tmp_path, monkeypatch):
    import benchmark_engine as bench
    import sys
    case = json.loads((bench.ROOT / "benchmarks/cases.json").read_text(encoding="utf-8"))[0]
    output = tmp_path / "out.json"
    monkeypatch.setattr(sys, "argv", ["bench", "--case", case["id"], "--real", "--repeat", "3",
                                     "--output", str(output), "--ledger", str(tmp_path / "ledger")])
    monkeypatch.setenv("LORE_REAL_MODEL", real_model.MODEL)
    monkeypatch.setattr(real_model, "load_provider", lambda *args: {"model": real_model.MODEL})
    replies = iter([11, 12, 13])
    monkeypatch.setattr(real_model, "generate_json", lambda *a, **kw: (
        case["request"], {"model": real_model.MODEL, "prompt_tokens": next(replies), "completion_tokens": 9}))
    bench.main()
    sys.argv.append("--resume")
    bench.main()
    report = json.loads(output.read_text(encoding="utf-8"))
    assert [c["prompt_tokens"] for c in report["calls"]] == [11, 12, 13]
    assert [r["repeat"] for r in report["results"]] == [1, 2, 3]


def test_failure_is_not_correct_infeasibility():
    from lore_curriculum.evaluation import aggregate, failed_case
    item = failed_case("x", 1, False, "timeout")
    report = aggregate([item])
    assert report["cases"] == 1 and report["correct"] == report["infeasible_correct"] == 0


def test_unseen_goal_and_non_adjacent_duplicate_are_blocking():
    from lore_curriculum import design, evaluate
    from test_engine import node, request
    raw = request(node("a"))
    raw["assessment"]["targets"] = ["unknown"]
    assert not evaluate(design(raw)).passed
    last = node("c", ["b"])
    last.update({k: node("a")[k] for k in ("demo", "practice", "evidence")})
    assert not evaluate(design(request(node("a"), node("b", ["a"]), last))).passed


def test_python_first_three_cannot_be_split_across_seven_lessons():
    from sample_courses import early_gaps
    rows = [{"title": title} for title in ["新建webtool", "启动终端", "创建main.py"]]
    assert len(early_gaps(rows)) == 3
    assert not early_gaps([{"demo": "创建webtool，在PowerShell运行main.py并看到print结果"},
                           {"demo": "读取data.txt"}, {"demo": "更换文件内容并比较输出变化"}])
    assert not early_gaps([{"demo": "创建webtool，在PowerShell运行main.py并看到print结果"},
                           {"demo": "读取data.txt"},
                           {"title": "更换输入并预测读取结果",
                            "demo": "先预测终端会显示什么，再运行核对。"}])


def test_python_outline_rejects_optional_structures_and_extra_report_fields():
    from sample_courses import outline_errors

    rows = [
        {
            "n": i,
            "requires": list(range(1, i)),
            "demo": (
                "创建 webtool，从地址栏启动 PowerShell，确认路径以 webtool 结尾并理解工作目录，再运行 main.py 并看到 print 结果"
                if i == 1 else
                "读取 data.txt 并显示内容"
                if i == 2 else
                "更换输入并比较输出"
                if i == 3 else
                "继续修改上一课程序并核对 report.txt"
            ),
            "practice": "换一份输入独立练习",
            "evidence": "结果与输入逐行一致",
            "recover": "回到上一课已验证版本检查",
            "introduces": [],
        }
        for i in range(1, 25)
    ]
    rows[19].update(
        demo="输出 ','.join(str(x) for x in sorted(bad))",
        practice="核对升序",
        evidence="行号升序",
        recover="检查排序",
        introduces=["sorted"],
    )
    errors = outline_errors(rows, "python")
    assert any("不需要的结构" in error for error in errors)
    assert any("sorted()" in error for error in errors)

    rows[1]["demo"] = "types[key] = types.get(key, 0) + 1"
    rows[1]["introduces"] = ["字典 get"]
    errors = outline_errors(rows, "python")
    assert any("坏行类型统计" in error for error in errors)

    rows[1]["demo"] = "把完整程序整理为 splitlines 版本"
    rows[1]["introduces"] = []
    errors = outline_errors(rows, "python")
    assert any("splitlines()" in error for error in errors)


def test_python_outline_allows_repeated_practice_without_new_concepts():
    from sample_courses import outline_errors

    rows = [
        {
            "n": i,
            "requires": list(range(1, i)),
            "demo": (
                "创建 webtool，从地址栏打开 PowerShell，确认路径以 webtool 结尾并理解工作目录，再运行 main.py 并看到 print 结果"
                if i == 1 else
                "读取 data.txt 并显示内容"
                if i == 2 else
                "更换输入并比较输出"
                if i == 3 else
                "继续修改上一课程序并核对 report.txt"
            ),
            "practice": "换一份输入独立练习",
            "evidence": "结果与输入逐行一致",
            "recover": "回到上一课已验证版本检查",
            "introduces": [],
        }
        for i in range(1, 25)
    ]
    assert not outline_errors(rows, "python")


def test_python_outline_does_not_treat_negative_bad_line_constraints_as_teaching():
    from sample_courses import outline_errors

    rows = [
        {
            "n": i,
            "requires": list(range(1, i)),
            "demo": (
                "创建 webtool，从地址栏打开 PowerShell，确认路径以 webtool 结尾并理解工作目录，再运行 main.py 并看到 print 结果"
                if i == 1 else
                "在 webtool 新建 data.txt，输入三行普通文本（无空行、无制表符），读取并显示"
                if i == 2 else
                "更换 data.txt 内容并比较输出"
                if i == 3 else
                "继续修改上一课程序并核对 report.txt"
            ),
            "practice": "换一份输入独立练习",
            "evidence": "结果与输入一致",
            "recover": "检查文件位置",
            "introduces": [],
        }
        for i in range(1, 25)
    ]
    assert not any("第2课只负责" in error for error in outline_errors(rows, "python"))


def test_python_outline_accepts_honest_print_extra_blank_line():
    from sample_courses import outline_errors

    rows = [
        {
            "n": i,
            "requires": list(range(1, i)),
            "demo": (
                "创建 webtool，从地址栏打开 PowerShell，确认路径以 webtool 结尾并理解工作目录，再运行 main.py 并看到 print 结果"
                if i == 1 else
                "新建 data.txt，UTF-8 保存，读取并显示"
                if i == 2 else
                "更换 data.txt 内容并比较输出"
                if i == 3 else
                "继续修改上一课程序并核对 report.txt"
            ),
            "practice": "换一份输入独立练习",
            "evidence": "结果与输入一致",
            "recover": "检查文件位置",
            "introduces": [],
        }
        for i in range(1, 25)
    ]
    corrected = (
        "在 webtool 根目录用记事本新建 data.txt，UTF-8 保存，内容两行：苹果\\n香蕉（末尾按回车）。"
        "main.py 改为：f=open('data.txt','r',encoding='utf-8')；text=f.read()；print(text)；f.close()。"
        "运行 python main.py，输出两行苹果、香蕉，末尾多一个空行（因 text 含末尾换行，print 又加一个换行）。"
    )
    rows[1]["demo"] = corrected
    errors = outline_errors(rows, "python")
    assert not any("第2课只负责" in error for error in errors)
    assert not any("示范输出与文件末尾换行矛盾" in error for error in errors)

    # An honest note in the evidence field, phrased as "会多一空行",
    # must not be mistaken for introducing blank-line validation.
    rows[1]["demo"] = "在 webtool 根目录用记事本新建 data.txt，写两行普通文本并保存为 UTF-8；main.py 读取全文并 print(text)。"
    rows[1]["evidence"] = "终端显示data.txt完整文本；因print又加一个换行，输出末尾会多一空行。"
    errors = outline_errors(rows, "python")
    assert not any("第2课只负责" in error for error in errors)

    # The same claim without acknowledging the extra newline is still a
    # real contradiction and must be rejected.
    rows[1]["evidence"] = "结果与输入一致"
    rows[1]["demo"] = "text=f.read()；print(text)；文件末尾有换行，运行后输出两行苹果、香蕉"
    errors = outline_errors(rows, "python")
    assert any("示范输出与文件末尾换行矛盾" in error for error in errors)


def test_python_outline_prompt_exposes_only_core_structures():
    from sample_courses import outline

    # The model-facing contract should not advertise optional structures as
    # milestones.  The actual API call is mocked so this remains offline.
    import sample_courses as samples
    seen = {}

    def fake_query(folder, name, prompt, provider, limit):
        if name == "assessment":
            return {
                "task": "完成 webtool，读取 data.txt 并写入 report.txt",
                "evidence": "report.txt 可核对",
                "failure": "无法运行",
                "checks": [
                    {"key": key, "action": key, "evidence": key, "final": key == "final"}
                    for key in (
                        "workspace", "initialrun", "readinput", "badlines",
                        "report", "independent", "final",
                    )
                ],
            }
        seen["prompt"] = prompt
        raise RuntimeError("stop after inspecting prompt")

    original = samples.query
    try:
        samples.query = fake_query
        with pytest.raises(RuntimeError):
            outline(__import__("pathlib").Path("."), "python", {"model": "deepseek-v4.1-flash-1214"}, guided=True)
    finally:
        samples.query = original
    assert "只能从以下核心结构" in seen["prompt"]
    assert "splitlines" not in seen["prompt"].split("只能从以下核心结构", 1)[1]


def test_python_assessment_keys_are_a_fixed_cross_stage_contract():
    from sample_courses import assessment_contract_errors

    base = {
        "task": "读取 data.txt 并把结果写入根目录 report.txt",
        "evidence": "可核对 report.txt",
        "failure": "结果错误",
        "checks": [
            {"key": key, "action": key, "evidence": key, "final": key == "final"}
            for key in (
                "workspace", "initialrun", "readinput", "badlines",
                "report", "independent", "final",
            )
        ],
    }
    assert assessment_contract_errors(base, "python") == []

    renamed = {**base, "checks": [dict(item) for item in base["checks"]]}
    renamed["checks"][2]["key"] = "count"
    errors = assessment_contract_errors(renamed, "python")
    assert any("[assessment-key-contract]" in error for error in errors)
    assert any("count" in error for error in errors)

    missing = {**base, "checks": base["checks"][:-1]}
    assert any("[assessment-key-contract]" in error for error in assessment_contract_errors(missing, "python"))

    reordered = {**base, "checks": list(reversed(base["checks"]))}
    assert any("[assessment-key-contract]" in error for error in assessment_contract_errors(reordered, "python"))


def test_reader_can_parse_sample_glossary():
    from sample_courses import render_glossary
    result = render_glossary([dict(name="术语", meaning="有特定含义的词", purpose="定位对象",
                                   example="文件", aliases=["term"], first=1, later=[2])])
    assert "**术语**:\n" in result and "_Avoid_: term" in result


def test_transfer_to_new_material_is_not_duplicate_evidence():
    from test_engine import node, request
    from lore_curriculum import design, evaluate
    first, second = node("一次函数"), node("二次函数", ["一次函数"])
    second["evidence"] = first["evidence"]
    assert evaluate(design(request(first, second))).passed


def test_outline_repair_checks_count_and_references():
    from sample_courses import outline_errors
    rows = [{"n": n, "requires": []} for n in range(1, 31)]
    assert not outline_errors(rows, "math")
    assert outline_errors(rows[:-5], "math")
    rows[0]["requires"] = [2]
    assert outline_errors(rows, "math")


def test_review_cannot_pass_invalid_or_missing_evidence():
    from sample_courses import validate_review
    for bad in ({"score": 110, "findings": []}, {"score": True, "findings": []},
                {"score": 98, "findings": [{"severity": "minor"}]}):
        with pytest.raises(ValueError):
            validate_review(bad)


def test_review_schema_failure_is_distinguished_from_course_failure():
    from sample_courses import ReviewValidationError, validate_review
    with pytest.raises(ReviewValidationError) as error:
        validate_review({"score": 90, "findings": [{"severity": "minor"}]})
    assert error.value.category == "review_content"


def test_frozen_summary_counts_review_schema_failures_as_errors():
    from frozen_trials import summarize
    rows = [{
        "case": "a", "repeat": 1, "feasible": True, "passed": False,
        "attempts": [{"passed": False, "review_error": {"category": "review_content"}}],
    }]
    report = summarize(rows)
    assert report["review_errors"] == 1 and not report["accepted"]


def test_repairs_do_not_replace_unrelated_lessons():
    from sample_courses import apply_corrections
    original = {"lessons": [{"id": "a", "demo": "旧", "result": "对"}, {"id": "b", "demo": "保留"}]}
    revised = apply_corrections(original, {"lessons": [{"id": "a", "demo": "新"}]})
    assert revised["lessons"][0] == {"id": "a", "demo": "新", "result": "对"}
    assert original["lessons"][0]["demo"] == "旧"
    assert revised["lessons"][1] == original["lessons"][1]
    with pytest.raises(ValueError):
        apply_corrections(original, {"lessons": [{"id": "bad", "demo": "错误"}]})


def test_material_checks_block_known_teaching_failures():
    from sample_courses import material_errors
    assert material_errors("python", {"id": "cap.1", "demo": "创建main.py，双击打开它，输入代码"})
    assert any("沿用 webtool/main.py" in item for item in material_errors(
        "python", {"id": "cap.1", "practice": "cd C:\\Users\\me\\Desktop\\myfirst && python hello.py"}
    ))
    assert material_errors("english", {"id": "cap.1", "demo": "Open the file.",
                                        "practice": "请读 Open the file. 再说出动作。"})
    assert material_errors("english", {"id": "cap.3", "practice": "Do not use it unless ready."})
    assert not material_errors("python", {"id": "cap.1", "demo": "双击进入webtool，打开记事本，另存为main.py"})
    assert not material_errors(
        "python",
        {"id": "cap.1", "demo": "注意：不要双击 `main.py` 来编辑，那样可能运行脚本。请用记事本打开。"},
    )
    assert not material_errors(
        "python",
        {
            "id": "cap.1",
            "demo": "用记事本打开main.py并编辑。",
            "recovery": "若双击main.py直接运行而不是编辑，请重新打开记事本再选择main.py。",
        },
    )
    assert any("文件名必须是main.py" in item for item in material_errors(
        "python",
        {"id": "cap.1", "demo": "进入webtool后另存为webtool\\main.py"},
    ))


@pytest.mark.parametrize("mark", ["，", "：", "；", "（", "）", "［", "］", "｛", "｝", "“", "”", "‘", "’"])
def test_python_material_rejects_fullwidth_code_punctuation(mark):
    from sample_courses import material_errors
    errors = material_errors("python", {"id": "cap.2", "demo": f"```python\nprint({mark}1)\n```"})
    assert any("ASCII半角标点" in error for error in errors)


def test_python_material_allows_chinese_prose_and_ascii_code():
    from sample_courses import material_errors
    row = {"id": "cap.2", "demo": "输入两行：苹果，香蕉。然后运行：\n```python\nprint('苹果')\n```"}
    assert not material_errors("python", row)


def test_python_material_checks_enforce_code_evolution_and_first_use_terms():
    from sample_courses import material_errors
    assert any("中文引号" in item for item in material_errors(
        "python", {"id": "cap.1", "demo": "```python\nprint(“hello”)\n```"}, []
    ))
    assert any("with 文件上下文" in item for item in material_errors(
        "python",
        {"id": "cap.10", "demo": "with open('data.txt') as f:\n    print(f.read())",
         "terms": []},
        [{"id": "cap.9", "terms": [{"name": "文件", "meaning": "资料", "purpose": "读取", "example": "data.txt"}]}],
    ))
    assert any("变量" in item for item in material_errors(
        "python",
        {"id": "cap.4", "demo": "变量 i = i + 1\nprint(i)", "terms": []},
        [],
    ))
    assert not any("变量" in item for item in material_errors(
        "python",
        {"id": "cap.4", "demo": "变量 i = i + 1\nprint(i)",
         "terms": [{"name": "变量", "meaning": "保存值的名字", "purpose": "记录", "example": "i"}]},
        [],
    ))


def test_python_material_checks_rejects_stripped_tab_detection_and_fake_skip():
    from sample_courses import material_errors
    bad = {
        "id": "cap.11",
        "demo": 's = line.strip()\nif s == "" or "\\t" in s:\n    bad += 1',
        "terms": [{"name": "变量", "meaning": "保存值的名字", "purpose": "记录", "example": "s"}],
    }
    assert any("strip() 后检查制表符" in item for item in material_errors("python", bad, []))
    assert any("缺少过滤分支" in item for item in material_errors(
        "python", {"id": "cap.9", "objective": "坏行不崩溃并跳过", "demo": "统计坏行", "terms": []}, []
    ))
    for code, invalid in [("for line in lines:\n    if line.strip() and '\\t' not in line:\n        valid += 1", False),
                          ("for line in lines:\n    print('continue')", True)]:
        defects = material_errors("python", dict(id="cap.9", objective="跳过坏行", demo=code))
        assert any("缺少过滤分支" in e for e in defects) == invalid
    assert not any("strip() 后检查制表符" in item for item in material_errors(
        "python",
        {"id": "cap.11", "demo": 's = line.strip()\nif "\\t" in line or s == "":\n    continue',
         "terms": [{"name": "变量", "meaning": "保存值的名字", "purpose": "记录", "example": "s"}]},
        [],
    ))


def test_python_badline_lessons_require_precise_strip_explanation():
    from sample_courses import material_errors

    correct = {
        "id": "cap.6",
        "explanation": (
            "strip()只去掉字符串开头和结尾的空白，包括首尾制表符，"
            "不会去掉行中间的制表符，所以必须在原始line上检查'\\t'。"
        ),
        "demo": "if '\\t' in line or not line.strip():\n    print('坏行')",
        "terms": [],
    }
    assert not any("strip() 与制表符" in item for item in material_errors("python", correct))

    vague = dict(correct, explanation="strip()会把制表符去掉，所以要在原始line上检查。")
    assert any("strip() 与制表符" in item for item in material_errors("python", vague))

    missing_middle = dict(
        correct,
        explanation="strip()会去掉开头和结尾的制表符，所以要在原始line上检查。",
    )
    assert any("strip() 与制表符" in item for item in material_errors("python", missing_middle))


def test_review_lesson_reusing_strip_code_does_not_require_reteaching_strip():
    from sample_courses import material_errors

    review = {
        "id": "cap.21",
        "objective": "用边界输入核对报告",
        "explanation": "判断坏行仍用原始line检查'\\t'或not line.strip()，坏行规则不变：空白行或任意位置含制表符的行都是坏行。",
        "demo": "if '\\t' in line or not line.strip():\n    print('坏行')",
        "terms": [],
    }
    assert not any("strip() 与制表符" in item for item in material_errors("python", review))


def test_cross_review_always_uses_the_other_model():
    from sample_courses import cross_reviewer
    assert cross_reviewer(real_model.MODEL) == real_model.QWEN
    assert cross_reviewer(real_model.QWEN) == real_model.MODEL
    with pytest.raises(ValueError):
        cross_reviewer("auto")


def test_previous_lessons_are_context_only_and_cannot_replace_current_ids():
    from types import SimpleNamespace
    from sample_courses import select_current
    batch = [SimpleNamespace(id="cap.2")]
    prior = [{"id": "cap.1", "result": "old"}]
    wanted = {"id": "cap.2"}
    for extra in ["cap.2", "cap.99"]:
        bad = {"lessons": [{"id": extra}, wanted]}
        assert select_current(bad, batch, prior) == bad
    assert select_current({"lessons": prior + [wanted]}, batch, prior) == {"lessons": [wanted]}


def test_transfer_sentences_cannot_reuse_previous_lesson_or_hide_behind_markup():
    from sample_courses import material_errors
    past = [{"demo": "例句：**Open the file.**", "practice": "Save the note."}]
    assert material_errors("english", {"practice": "请翻译 `OPEN the file!`"}, past)
    assert material_errors("english", {"practice": "Save the note."}, past)
    assert not material_errors("english", {"practice": "Open the folder."}, past)


def test_glossary_tracks_actual_later_mentions_without_redefinition():
    from sample_courses import glossary_entries
    term = dict(name="终端", meaning="窗口", purpose="操作", example="打开", aliases=["Terminal"])
    entries = glossary_entries([{"terms": [term]}, {"terms": [], "demo": "回到 Terminal。"},
                                {"terms": [term], "practice": "打开终端。"}])
    assert entries == [dict(term, first=1, later=[2, 3])]


def test_planned_structure_order_and_terms_follow_teaching_order_across_batches():
    from sample_courses import batch_material_errors, structure_first_use
    from types import SimpleNamespace as Node
    nodes = [Node(id=f"cap.{n}", demo="", practice="", evidence="", recover="") for n in range(1, 13)]
    nodes[3].demo = "for line in f: print(line)"
    nodes[5].demo = "循环中写if not line.strip(): continue"
    nodes[11].demo = "使用 with open('data.txt') as f:"
    first = structure_first_use(nodes)
    earlier = [{"id": "cap.4", "terms": [{"name": "循环"}]}]
    rows = [{"id": "cap.5", "demo": "循环会重复执行。下次再学 continue。"},
            {"id": "cap.6", "demo": "```python\nfor line in f:\n    if not line.strip(): continue\n```"},
            {"id": "cap.12", "demo": "with open('data.txt') as f:\n    print(f.read())"}]
    assert batch_material_errors("python", earlier + rows, [], first) == []
    assert batch_material_errors("python", rows, earlier, first) == []
    rows[1]["id"] = "cap.5"
    assert any("提前使用continue" in f for f in batch_material_errors("python", rows, earlier, first))
    assert any("循环" in f for f in batch_material_errors("python", rows[:1] + earlier, [], first))


def test_structure_first_use_scans_demo_even_when_introduces_is_declared():
    from sample_courses import structure_first_use
    from types import SimpleNamespace as Node

    node5 = Node(
        introduces=["if 条件"],
        demo="循环内：if not line.strip(): print('空白行')；else: print(line)。",
    )
    node6 = Node(introduces=["else 分支"], demo="循环内：if bad: print('坏行')；else: print(line)。")
    first = structure_first_use([Node(introduces=[], demo=""), node5, node6])
    # node index 1 is lesson 2; both structures already appear in its demo.
    assert first["if 条件"] == 2
    assert first["else 分支"] == 2


def test_only_executable_python_introduces_syntax():
    from sample_courses import material_errors
    row = {"id": "cap.1", "demo": "以后再讲 continue\n```python\nprint('continue')  # continue\n```"}
    assert not material_errors("python", row)
    row["demo"] = "```python\nfor item in items:\n    continue\n```"
    assert any("提前使用" in f for f in material_errors("python", row))


def test_project_snapshot_preserves_exact_input_and_requires_matching_code():
    from sample_courses import _python_state, project_errors
    row = dict(id="cap.6", demo="```python\nf=open('other.txt', encoding='utf-8')\nprint(f.read())\nf.close()\n```",
               workspace={"input": "other.txt", "text": "a\tb\nc", "stdout": "a\tb\nc\n", "report": None})
    state = _python_state([row])
    assert state["工作区"]["text"] == "a\tb\nc"
    assert "other.txt" in state["工作区"]["main.py"]
    assert not project_errors(row, [])
    changed = dict(row, workspace=dict(row["workspace"], input="new.txt"), demo="沿用上课代码")
    assert project_errors(changed, [row])
    changed["workspace"]["input"] = "../other.txt"
    assert project_errors(changed, [row])
    assert project_errors(dict(row, demo="```python\nprint(x)\n```"), [])


def test_workspace_parser_does_not_parse_lesson_prose_as_python():
    from sample_courses import project_errors

    row = {
        "id": "cap.3",
        "demo": "把data.txt改成含一行空行的三行文本，先预测再运行python main.py。",
        "workspace": {
            "input": "data.txt",
            "text": "甲\n\n乙\n",
            "stdout": "甲\n\n乙\n\n",
            "report": None,
        },
    }
    errors = project_errors(row, [])
    assert "示范必须给出完整的 main.py" in errors
    assert not any("语法错误" in item for item in errors)


def test_material_bundle_displays_exact_inputs_without_active_shell_interpolation():
    from lore_curriculum.workspace import render_workspace
    row = dict(id="cap.2", demo="", workspace={"input": "data.txt", "text": "a\tb\n'$(oops)", "stdout": "", "report": None})
    result = render_workspace(row, [])
    assert "a⇥b↓" in result and "''$(oops)" in result and "data.txt" in result


def test_reuse_sample_does_not_accept_another_author_or_partial_course(tmp_path):
    from sample_courses import reuse_plan, MODEL
    folder = tmp_path / MODEL / "python" / "1"
    folder.mkdir(parents=True)
    (folder / "plan.json").write_text("{}", encoding="utf-8")
    with pytest.raises(ValueError, match="来源"):
        reuse_plan(folder, real_model.QWEN, "python")
    with pytest.raises(ValueError):
        reuse_plan(folder, MODEL, "python")


def test_planned_practice_contract_rejects_replaced_files_commands_and_literals():
    from sample_courses import planned_content_errors
    planned = {
        "id": "cap.2",
        "demo": "运行 `python main.py` 读取 `data.txt`。",
        "practice": "把data.txt改成两行：`红`、`蓝`，运行 `python main.py`。",
    }
    good = {
        "id": "cap.2",
        "practice": "把data.txt改成两行：`红`、`蓝`，运行 `python main.py`，核对输出。",
    }
    bad = {
        "id": "cap.2",
        "practice": "把records.txt改成两行：`猫`、`狗`，运行 `python records.py`。",
    }
    assert planned_content_errors(good, planned) == []
    errors = planned_content_errors(bad, planned)
    assert errors and "data.txt" in errors[0] and "红" in errors[0]


def test_planned_practice_contract_accepts_visual_tab_notation():
    from sample_courses import planned_content_errors

    planned = {
        "id": "cap.6",
        "demo": "读取 data.txt。",
        "practice": "data.txt改为：红、空行、x\ty、绿、\t开头、蓝。",
    }
    good = {
        "id": "cap.6",
        "practice": "把 data.txt 改为：红、空行、x[Tab]y、绿、[Tab]开头、蓝，运行并核对。",
    }
    bad = {
        "id": "cap.6",
        "practice": "把 data.txt 改为：红、空行、x y、绿、开头、蓝，运行并核对。",
    }
    assert planned_content_errors(good, planned) == []
    errors = planned_content_errors(bad, planned)
    assert errors and "planned 练习契约" in errors[0]


def test_planned_practice_contract_keeps_rename_and_restore_workflow():
    from sample_courses import planned_content_errors

    planned = {
        "id": "cap.20",
        "demo": "运行 `python main.py`，核对 `report.txt`。",
        "practice": "把新数据写入 `other.txt`，临时改名 `other.txt` 为 `data.txt` 运行并恢复。",
    }
    good = {
        "id": "cap.20",
        "practice": "把新数据写入 other.txt，临时把 other.txt 改名为 data.txt 后运行核对，最后恢复原文件名。",
    }
    bad = {
        "id": "cap.20",
        "practice": "把新数据写入 other.txt，运行 python main.py 并核对 report.txt 与 data.txt。",
    }
    assert planned_content_errors(good, planned) == []
    errors = planned_content_errors(bad, planned)
    assert errors and "缺少流程动作" in errors[0] and "恢复原文件名" in errors[0]
    planned_with_evidence = {
        "id": "cap.20",
        "demo": "按完整流程演练：临时替换陌生文件核对、恢复文件名。",
        "practice": "换一份新 data.txt 重复完整流程。",
        "evidence": "完整流程走通，陌生文件已恢复。",
    }
    errors = planned_content_errors(bad, planned_with_evidence)
    assert errors and "缺少流程动作" in errors[0] and "恢复原文件名" in errors[0]


def test_planned_practice_contract_keeps_comma_separated_expected_numbers():
    from sample_courses import planned_content_errors

    planned = {
        "id": "cap.19",
        "demo": "运行 `python main.py`，核对 report.txt。",
        "practice": (
            "data.txt改为10行：一、空行、二\t三、四、\t五、六、七\t八、九、空行、十，"
            "运行核对有效行数6、坏行行号2,3,5,7,9。"
        ),
    }
    good = {
        "id": "cap.19",
        "practice": (
            "把 data.txt 改为 10 行：第 1 行一，第 2 行空行，第 3 行二[Tab]三，"
            "第 4 行四，第 5 行 [Tab]五，第 6 行六，第 7 行七[Tab]八，第 8 行九，"
            "第 9 行空行，第 10 行十。运行核对有效行数 6、坏行行号 2,3,5,7,9。"
        ),
    }
    assert planned_content_errors(good, planned) == []


def test_workspace_verification_exposes_lines_and_observed_output(monkeypatch):
    import sample_courses

    captured = []
    monkeypatch.setattr(
        sample_courses, "project_snapshot",
        lambda rows, target=None: captured.append(target) or {},
    )

    class Replay:
        def observe(self, snapshot):
            return {"stdout": "a\n", "report": None}, []

    rows = [{
        "id": "cap.1",
        "workspace": {
            "input": "data.txt",
            "text": "红\n\n",
            "stdout": "a\n",
            "report": None,
            "variants": [{
                "id": "other", "input": "other.txt", "text": "\na\tb\n",
                "stdout": "wrong", "report": "",
            }],
        },
    }]
    checks = sample_courses.workspace_verification(rows, Replay())
    assert [check["line_count"] for check in checks] == [2, 2]
    assert checks[0]["lines"] == ["1: 红", "2: (空行)"]
    assert checks[1]["lines"] == ["1: (空行)", "2: a<TAB>b"]
    assert checks[0]["matches_declared"] is True
    assert checks[1]["matches_declared"] is False
    assert captured[1]["input"] == "data.txt"
    assert checks[1]["input"] == "other.txt"
    assert checks[1]["run_input"] == "data.txt"
    corrections = sample_courses.canonicalize_workspace(rows, Replay())
    assert rows[0]["workspace"]["variants"][0]["stdout"] == "a\n"
    assert rows[0]["workspace"]["variants"][0]["report"] is None
    assert [item["field"] for item in corrections] == ["stdout", "report"]
    assert captured[-1]["input"] == "data.txt"


def test_planned_contract_is_integrated_into_batch_validation():
    from sample_courses import batch_material_errors
    planned = [{"id": "cap.1", "demo": "", "practice": "运行 `python main.py`，输入 `开始学习`。"}]
    rows = [{"id": "cap.1", "practice": "运行 `python main.py`，输入 `准备就绪`。"}]
    errors = batch_material_errors("python", rows, [], planned=planned)
    assert any("planned 练习契约" in error for error in errors)


def test_python_outline_rejects_read_print_trailing_newline_contradiction():
    from sample_courses import python_core_outline_errors
    rows = [{
        "n": 2,
        "introduces": [],
        "title": "读取文本",
        "demo": (
            "文件末尾按回车。代码为 ```python\n"
            "text = f.read()\nprint(text)\n```，输出两行。"
        ),
        "practice": "换一份输入后运行。",
        "evidence": "看到输出。",
        "recover": "检查文件。",
    }]
    errors = python_core_outline_errors(rows)
    assert any("示范输出与文件末尾换行矛盾" in error for error in errors)


def test_python_outline_requires_first_lesson_path_check_and_delays_bad_rows():
    from sample_courses import python_core_outline_errors
    rows = [
        {
            "n": 1, "introduces": [], "title": "创建项目",
            "demo": "地址栏打开PowerShell，运行python main.py。",
            "practice": "修改print后运行。", "evidence": "看到输出。", "recover": "检查文件。",
        },
        {
            "n": 2, "introduces": [], "title": "读取文本",
            "demo": "创建data.txt并读取。",
            "practice": "加入一个空行和Tab后运行。",
            "evidence": "读取文本。", "recover": "检查文件。",
        },
    ]
    errors = python_core_outline_errors(rows)
    assert any("确认PowerShell当前路径" in error for error in errors)
    assert any("空行和制表符" in error for error in errors)


def test_python_outline_rejects_ambiguous_first_lesson_save_path():
    from sample_courses import python_core_outline_errors
    rows = [{
        "n": 1,
        "demo": "进入webtool后用记事本另存为webtool\\main.py。",
        "practice": "修改print后运行。",
        "evidence": "看到输出。",
        "recover": "检查文件。",
    }]
    errors = python_core_outline_errors(rows)
    assert any("文件名必须写main.py" in error for error in errors)


def test_python_outline_rejects_internally_contradictory_data_counts():
    from sample_courses import python_outline_data_errors

    contradictory = [{
        "n": 19,
        "practice": (
            "data.txt改为10行：一、空行、二\t三、四、\t五、六、七\t八、九、空行、十，"
            "运行核对有效行数6、坏行行号2,3,5,7,9。"
        ),
    }]
    errors = python_outline_data_errors(contradictory)
    assert any("第19课 practice" in error and "应有5行有效，却写有效行数6" in error
               for error in errors)

    consistent = [{
        "n": 19,
        "practice": (
            "data.txt改为10行：一、空行、二\t三、四、\t五、六、七\t八、九、空行、十，"
            "运行核对有效行数5、坏行行号2,3,5,7,9。"
        ),
    }]
    assert not python_outline_data_errors(consistent)


def test_workspace_material_contract_rejects_mismatched_demo_facts():
    from lore_curriculum.workspace import workspace_material_errors

    row = {
        "id": "cap.19",
        "demo": "共4行，坏行是2,4，有效行总数为2。",
        "workspace": {
            "input": "data.txt",
            "text": "甲\n\n乙\n丙\n",
            "stdout": "",
            "report": "",
        },
    }
    errors = workspace_material_errors(row)
    assert any("坏行号与 demo 不一致" in item for item in errors)
    assert any("有效行数与 demo 不一致" in item for item in errors)


def test_workspace_material_contract_requires_named_variants_for_two_boundaries():
    from lore_curriculum.workspace import workspace_material_errors

    row = {
        "id": "cap.21",
        "demo": "先做无坏行，再做全是坏行，分别运行并核对结果。",
        "workspace": {
            "input": "data.txt",
            "text": "甲\n乙\n",
            "stdout": "",
            "report": "",
        },
    }
    errors = workspace_material_errors(row)
    assert any("必须提供命名 variants" in item for item in errors)


def test_workspace_material_contract_accepts_named_boundary_variants():
    from lore_curriculum.workspace import workspace_material_errors

    row = {
        "id": "cap.21",
        "demo": (
            "无坏行：共2行，坏行为空，有效行总数为2。"
            "全是坏行：共2行，坏行是1,2，有效行总数为0。"
        ),
        "workspace": {
            "input": "allgood.txt",
            "text": "甲\n乙\n",
            "stdout": "",
            "report": "",
            "variants": [{
                "id": "allbad",
                "input": "allbad.txt",
                "text": "\n \n",
                "stdout": "",
                "report": "",
            }],
        },
    }
    assert workspace_material_errors(row) == []


def test_workspace_output_contract_rejects_demo_order_mismatch():
    from lore_curriculum.workspace import workspace_output_errors

    row = {
        "id": "cap.8",
        "demo": (
            "运行后终端显示：\n\n"
            "```text\n"
            "2\n3\n4\n有效行\n有效行\n2\n"
            "```\n"
        ),
        "workspace": {
            "input": "data.txt",
            "text": "普通一\n\n \n甲\t乙\n普通二\n",
            "stdout": "有效行\n2\n3\n4\n有效行\n2\n",
            "report": None,
        },
    }
    errors = workspace_output_errors(row)
    assert any("终端输出与workspace" in item for item in errors)


def test_workspace_output_contract_accepts_exact_demo_output():
    from lore_curriculum.workspace import workspace_material_errors

    stdout = "有效行\n2\n3\n4\n有效行\n2\n"
    row = {
        "id": "cap.8",
        "demo": "终端显示：\n\n```text\n" + stdout + "```\n",
        "workspace": {
            "input": "data.txt",
            "text": "普通一\n\n \n甲\t乙\n普通二\n",
            "stdout": stdout,
            "report": None,
        },
    }
    assert workspace_material_errors(row) == []


def test_workspace_output_contract_accepts_echoed_command_line():
    from lore_curriculum.workspace import workspace_material_errors

    row = {
        "id": "cap.1",
        "demo": "运行命令与输出：\n```text\npython main.py\nwebtool启动\n```\n",
        "workspace": {
            "input": None,
            "text": "",
            "stdout": "webtool启动\n",
            "report": None,
        },
    }
    assert workspace_material_errors(row) == []


def test_workspace_line_count_ignores_other_file_in_delivery_demo():
    from lore_curriculum.workspace import workspace_material_errors

    row = {
        "id": "cap.20",
        "demo": (
            "用记事本创建data.txt，内容为6行：第1行甲，第2行空行，第3行乙[Tab]丙，"
            "第4行丁，第5行[Tab]开头，第6行戊。运行后有效行数为3、坏行行号2,3,5。"
            "接着把另一份陌生文件other.txt改名为data.txt"
            "（other.txt内容为：一、空行、二[Tab]三、四，共4行）。"
        ),
        "workspace": {
            "input": "data.txt",
            "text": "甲\n\n乙\t丙\n丁\n\t开头\n戊\n",
            "stdout": "甲\n\n丁\n\n戊\n\n3\n坏行行号：2,3,5\n",
            "report": "有效行数：3\n坏行行号：2,3,5\n",
        },
    }
    assert workspace_material_errors(row) == []


def test_workspace_output_contract_ignores_python_fence_before_output():
    from lore_curriculum.workspace import workspace_output_errors

    row = {
        "id": "cap.2",
        "demo": (
            "运行`python main.py`，终端显示完整文本，末尾多一个空行。\n\n"
            "完整main.py如下：\n```python\n"
            "text = open('data.txt', encoding='utf-8').read()\nprint(text)\n"
            "```\n运行输出：\n```text\n苹果\n香蕉\n\n```"
        ),
        "workspace": {
            "input": "data.txt",
            "text": "苹果\n香蕉\n",
            "stdout": "苹果\n香蕉\n\n",
            "report": None,
        },
    }
    assert workspace_output_errors(row) == []
    wrong = dict(
        row,
        demo=row["demo"].replace("```text\n苹果\n香蕉\n\n```", "```text\n苹果\n梨子\n\n```"),
    )
    assert any("终端输出与workspace" in item for item in workspace_output_errors(wrong))


def test_workspace_output_contract_accepts_cycle_between_declared_variants():
    from lore_curriculum.workspace import workspace_output_errors

    row = {
        "id": "cap.3",
        "demo": (
            "先改为一行春天：\n```text\npython main.py\n春天\n\n```\n"
            "再改回苹果和香蕉：\n```text\npython main.py\n苹果\n香蕉\n\n```\n"
        ),
        "workspace": {
            "input": "data.txt",
            "text": "春天\n",
            "stdout": "春天\n\n",
            "report": None,
            "variants": [{
                "id": "fruit",
                "input": "data.txt",
                "text": "苹果\n香蕉\n",
                "stdout": "苹果\n香蕉\n\n",
                "report": None,
            }],
        },
    }
    assert workspace_output_errors(row) == []
    wrong = dict(row, demo=row["demo"] + "再运行，终端显示：\n```text\n香蕉\n\n```\n")
    assert any("终端输出与workspace" in item for item in workspace_output_errors(wrong))


def test_workspace_output_contract_matches_variants_named_in_demo_prose():
    from lore_curriculum.workspace import workspace_material_errors

    clean = "有效行\n有效行\n[]\n\n2\n"
    allbad = "坏行\n坏行\n[1, 2]\n1,2\n0\n"
    row = {
        "id": "cap.21",
        "demo": (
            "第一份clean.txt共2行，全是普通文字，核对有效行总数2、坏行行号为空。"
            "第一份clean.txt运行后终端输出：\n\n```text\n" + clean + "```\n\n"
            "第二份allbad.txt共2行：第1行完全为空，第2行只有一个空格。"
            "核对有效行总数0、坏行行号1,2。"
            "第二份allbad.txt运行后终端输出：\n\n```text\n" + allbad + "```\n"
        ),
        "workspace": {
            "input": "data.txt",
            "text": "甲\n乙\n",
            "stdout": clean,
            "report": None,
            "variants": [{
                "id": "allbad",
                "input": "allbad.txt",
                "text": "\n \n",
                "stdout": allbad,
                "report": None,
            }],
        },
    }
    assert workspace_material_errors(row) == []


def test_python_material_validator_ignores_ui_file_list_phrase():
    from sample_courses import material_errors

    row = {
        "id": "cap.1",
        "demo": "在资源管理器的目录列表中找到 webtool 文件夹。",
        "terms": [],
    }
    errors = material_errors("python", row)
    assert not any("术语“列表”" in item for item in errors)

def test_python_first_lesson_rejects_unplanned_variable_claim_and_assignment():
    from sample_courses import material_errors

    clean = {
        "id": "cap.1",
        "objective": "在 webtool 目录保存 main.py 并运行第一行 print，看到输出。",
        "demo": "在记事本写入并保存：\n```python\nprint('webtool启动')\n```\n运行 `python main.py`。",
        "practice": "把文字改成“你好，webtool”后再次运行。",
        "solution": "```python\nprint('你好，webtool')\n```",
        "terms": [{"name": "print", "aliases": []}],
    }
    assert material_errors("python", clean) == []
    claimed = dict(clean, objective="理解终端、工作目录、变量与赋值。")
    assert any("变量/赋值" in item for item in material_errors("python", claimed))
    negated = dict(clean, objective="本课不使用变量或赋值，只运行 print。")
    assert not any("变量/赋值" in item for item in material_errors("python", negated))
    assignment = dict(clean, demo="```python\nname = 'webtool'\nprint(name)\n```")
    assert any("不得提前引入变量赋值" in item for item in material_errors("python", assignment))
    glossary = dict(clean, terms=[{"name": "变量", "aliases": ["赋值"]}])
    assert any("terms 不得提前定义" in item for item in material_errors("python", glossary))
    second = dict(claimed, id="cap.2")
    assert not any("第1课" in item for item in material_errors("python", second))


def test_python_accurate_strip_clause_is_not_flagged_for_middle_tabs():
    from sample_courses import material_errors

    accurate = {
        "id": "cap.19",
        "explanation": (
            "strip()：它只去掉字符串开头和结尾的空白（包括空格、制表符、换行符等），"
            "不会去掉行中间的空格或制表符。所以判断制表符要用原始 line。"
        ),
        "demo": "if '\\t' in line or not line.strip():\n    print('坏行')",
        "terms": [],
    }
    assert not any("strip() 与制表符" in item for item in material_errors("python", accurate))
    vague = dict(accurate, explanation="strip() 会把制表符去掉，所以要在原始 line 检查。")
    assert any("strip() 与制表符" in item for item in material_errors("python", vague))
    tab_only = {
        "id": "cap.20",
        "explanation": "用 `'\\t' in line` 判断原始行里是否含制表符。",
        "demo": "if '\\t' in line:\n    print('含制表符')",
        "terms": [],
    }
    assert not any("strip() 与制表符" in item for item in material_errors("python", tab_only))


def test_workspace_bad_line_count_is_not_read_as_total_line_count():
    from lore_curriculum.workspace import workspace_material_errors

    bad = {3, 7, 11, 16, 20}
    text = "\n".join("\u3000" if number in bad else f"有效行{number}" for number in range(1, 23))
    row = {
        "id": "cap.19",
        "demo": "先看文件：共有22行，其中坏行是第3、7、11、16、20行，共5行，其余都是有效行。",
        "workspace": {"input": "data.txt", "text": text, "stdout": "", "report": ""},
    }
    assert workspace_material_errors(row) == []
    wrong = dict(row, demo="先看文件：共有5行，其中坏行是第3、7、11、16、20行，共5行。")
    assert any("总行数" in item for item in workspace_material_errors(wrong))


def test_workspace_boundary_variant_owns_its_terminal_output_without_matching_id():
    from lore_curriculum.workspace import workspace_output_errors

    clean = "有效行\n2\n"
    allbad = "坏行\n坏行\n[1, 2]\n1,2\n0\n"
    row = {
        "id": "cap.21",
        "demo": (
            "第一份数据无坏行，运行后终端输出：\n\n```text\n" + clean + "```\n\n"
            "第二份数据全是坏行，运行后终端输出：\n\n```text\n" + allbad + "```\n"
        ),
        "workspace": {
            "input": "data.txt", "text": "甲\n乙", "stdout": clean, "report": "",
            "variants": [{
                "id": "边界二", "input": "空行.txt", "text": "\n \n",
                "stdout": allbad, "report": "",
            }],
        },
    }
    assert workspace_output_errors(row) == []


def test_debug_lesson_wrong_intermediate_report_is_not_compared_with_final_workspace():
    from lore_curriculum.workspace import workspace_material_errors

    stdout = "有效行\n有效行\n坏行\n有效行\n有效行\n[3]\n3\n4\n"
    demo = (
        "**第二步：故意改错坏行条件**\n\n"
        "运行后终端输出：\n\n```text\n有效行\n有效行\n有效行\n有效行\n有效行\n[]\n\n5\n```\n\n"
        "打开 report.txt，内容变成：\n\n```text\n有效行总数：5\n坏行行号：\n```\n\n"
        "把条件改回，保存。\n\n"
        "**第三步：故意制造缩进错误**\n\n"
        "运行会看到 IndentationError。\n\n"
        "按行号修正后，重新运行 `python main.py`，终端输出：\n\n```text\n" + stdout + "```\n\n"
        "report.txt：\n\n```text\n有效行总数：4\n坏行行号：3\n```\n"
    )
    row = {
        "id": "cap.22",
        "demo": demo,
        "workspace": {
            "input": "data.txt",
            "text": "第一行\n第二行\n甲\t乙\n第四行\n第五行\n",
            "stdout": stdout,
            "report": "有效行总数：4\n坏行行号：3\n",
        },
    }
    assert workspace_material_errors(row) == []
