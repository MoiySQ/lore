from __future__ import annotations

import asyncio
import json
import re

import pytest

from app import course_compiler as compiler, course_facts as facts
from app.course_fixtures import fixture


def course():
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    return facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))


def spec_for(scope):
    return compiler.LessonSpec(id=scope["lesson"]["id"], source_hash=facts.digest(scope),
                               review={"findings": []}, **{r: fixture(r, {"scope": scope})
                               for r in ("explain", "example", "activities")})


def test_graph_guards():
    for edit in ({"requires": ["request.2"]}, {"interfaces": ["undefined"]}, {"covers": [5]}):
        raw = course().model_dump()
        raw["plan"]["capabilities"][0].update(edit)
        with pytest.raises(ValueError):
            facts.CourseFacts.model_validate(raw)
    raw = course().model_dump()
    raw["plan"]["milestones"][0]["lessons"][0]["teaches"].append("request.1")
    with pytest.raises(ValueError, match="重复教授"):
        facts.CourseFacts.model_validate(raw)
    with pytest.raises(IndexError):
        course().scope(0)


def test_embedded_lesson_survives_missing_registry_without_losing_integrity(tmp_path, monkeypatch):
    from app import plugins
    from app.plugin_runtime import Registry
    raw = course().model_dump()
    tool = dict(id="demo", plugin_id="python-runner", mode="code_runner", title="练习")
    raw["plan"]["milestones"][0]["lessons"][0]["embedded_tools"] = [tool]
    data = facts.CourseFacts.model_validate(raw)
    facts.save(tmp_path, data)
    spec = spec_for(data.scope(1))
    asyncio.run(compiler.publish(tmp_path, data, 1, spec))
    monkeypatch.setattr(plugins, "registry", Registry([]))
    facts._parse.cache_clear()
    with pytest.raises(ValueError, match="未注册"):
        facts.CourseFacts.model_validate(raw)
    assert compiler.verified(tmp_path, 1, spec.id)
    tool["permissions"] = ["network"]
    (tmp_path / facts.FILE).write_text(facts.canonical(raw), encoding="utf8")
    assert facts.load(tmp_path).model_dump() == raw
    assert not compiler.verified(tmp_path, 1, spec.id)


def test_model_generated_human_ids_are_normalized_consistently():
    raw = course().model_dump()
    raw["plan"]["project"]["interfaces"] = [{
        "id": "读取日志接口",
        "name": "读取日志",
        "input": "文件",
        "output": "记录",
        "error_policy": "记录坏行",
    }]
    raw["plan"]["project"]["interfaces"][0]["id"] = "读取日志接口"
    raw["plan"]["capabilities"][0]["interfaces"] = ["读取日志接口"]
    parsed = facts.CourseFacts.model_validate(raw)
    interface_id = parsed.plan.project.interfaces[0].id
    assert interface_id == facts.normalize_key("读取日志接口")
    assert parsed.plan.capabilities[0].interfaces == [interface_id]
    assert interface_id[0].isalpha() and len(interface_id) <= 64


def test_plan_shape_drift_is_coerced_before_strict_validation():
    raw = course().plan.model_dump()
    raw["project"]["environments"] = "本地 Python 运行环境"
    raw["capabilities"][0]["requires"] = ""
    raw["project"]["interfaces"] = [{
        "id": "log-reader", "name": "日志读取", "input": "文本", "output": "记录", "error_policy": "记录坏行",
    }]
    raw["capabilities"][0]["interfaces"] = "log-reader"
    raw["milestones"][0]["lessons"] = raw["milestones"][0]["lessons"][0]
    normalized = facts.coerce_plan_payload(raw)
    parsed = facts.MilestonePlan.model_validate(normalized)
    assert parsed.project.environments[0].kind == "generic"
    assert parsed.capabilities[0].requires == []
    assert isinstance(parsed.capabilities[0].interfaces, list)
    assert len(parsed.milestones[0].lessons) == 1


def test_flattened_single_milestone_lessons_are_moved_without_invention():
    raw = course().plan.model_dump()
    raw["milestones"] = [raw["milestones"][0]]
    raw["milestones"][0]["lessons"] = []
    raw["lessons"] = [{
        "title": "读取日志",
        "teaches": [raw["capabilities"][0]["id"]],
        "goal": "读取日志并解释结果",
    }]
    normalized = facts.coerce_plan_payload(raw)
    assert "lessons" not in normalized
    assert normalized["milestones"][0]["lessons"][0]["title"] == "读取日志"


def test_qwen_flattened_milestone_shape_is_recovered_only_when_unambiguous():
    raw = course().plan.model_dump()
    capabilities = raw["capabilities"]
    raw["milestones"] = [{
        "id": "stage.recovered",
        "deliverable": "完成日志核对",
        "evidence": ["给出结果", "说明步骤"],
        "variant": "替换输入",
        "lessons": "teaches",
        "goal": "读取第一类日志",
    }, {
        "title": "汇总第二类日志",
        "teaches": capabilities[1]["id"],
        "goal": "汇总并解释第二类日志",
    }]
    normalized = facts.coerce_plan_payload(raw)
    assert len(normalized["milestones"]) == 1
    lessons = normalized["milestones"][0]["lessons"]
    assert [lesson["teaches"] for lesson in lessons] == [
        [capabilities[0]["id"]],
        [capabilities[1]["id"]],
    ]
    assert lessons[0]["goal"] == "读取第一类日志"


def test_ambiguous_flattened_milestone_shape_is_not_guessed():
    raw = course().plan.model_dump()
    raw["milestones"] = [{
        "id": "stage.ambiguous",
        "deliverable": "完成日志核对",
        "evidence": ["给出结果", "说明步骤"],
        "variant": "替换输入",
        "lessons": "teaches",
        "goal": "读取第一类日志",
    }, {
        "title": "汇总第二类日志",
        "teaches": raw["capabilities"][1]["id"],
        "goal": "汇总并解释第二类日志",
    }, {
        "title": "额外日志",
        "teaches": raw["capabilities"][1]["id"],
        "goal": "重复教授第二类日志",
    }]
    normalized = facts.coerce_plan_payload(raw)
    assert len(normalized["milestones"]) == 3
    assert normalized["milestones"][0]["lessons"] == []


def test_missing_final_checks_are_projected_only_from_contiguous_coverage():
    raw = course().plan.model_dump()
    raw.pop("final_checks")
    normalized = facts.coerce_plan_payload(raw)
    assert normalized["final_checks"] == [1]
    raw["capabilities"][1]["covers"] = [3]
    normalized = facts.coerce_plan_payload(raw)
    assert "final_checks" not in normalized


def test_stage_level_lesson_fields_are_moved_without_guessing_content():
    raw = course().plan.model_dump()
    stage = raw["milestones"][0]
    lesson = stage["lessons"][0]
    stage["lessons"] = "teaches"
    stage["goal"] = lesson["goal"]
    stage["teaches"] = lesson["teaches"][0]
    stage.pop("id")
    stage.pop("deliverable")
    stage.pop("evidence")
    stage.pop("variant")
    normalized = facts.coerce_plan_payload(raw)
    assert normalized["milestones"][0]["lessons"][0]["title"] == raw["capabilities"][0]["name"]
    assert normalized["milestones"][0]["lessons"][0]["teaches"] == [raw["capabilities"][0]["id"]]


def test_only_prose_can_define_additional_navigation():
    scope = course().scope(1)
    section = spec_for(scope).example
    section.body += "\n```python\n# 注释\nprint('### 示例')\n```"
    section.validate_for(scope)
    section.body += "\n~~~\n```"
    with pytest.raises(ValueError, match="代码围栏"):
        section.validate_for(scope)


@pytest.mark.parametrize("navigation", ["[跳转](url)", '<a href="url">跳转</a>', "标题\n====", "[跳转][id]\n\n[id]: url"])
def test_web_code_is_distinct_from_live_navigation(navigation):
    scope = course().scope(1)
    section = spec_for(scope).example
    section.body += '\n\n示例 `<a href="url">跳转</a>` 与 `[跳转](url)` 都是代码。'
    section.validate_for(scope)
    section.body += "\n\n" + navigation
    with pytest.raises(ValueError, match="导航"):
        section.validate_for(scope)


def test_section_rejects_invalid_python_and_repeated_prose():
    scope = course().scope(1)
    section = spec_for(scope).example
    original = section.body
    section.body += "\n```python\nprint(\n```"
    with pytest.raises(ValueError, match="Python 示例语法错误"):
        section.validate_for(scope)
    section.body = f"{original}\n\n{original}"
    with pytest.raises(ValueError, match="重复段落"):
        section.validate_for(scope)


def test_section_coercion_splits_long_prose_outside_code_fences():
    scope = course().scope(1)
    section = spec_for(scope).example
    sentence = "核对输入样例时先确认字段名、单位与边界条件，再按顺序观察处理结果并记录依据。"
    paragraph = sentence * 18
    fence = "```python\nprint('GET /items 200')\n```"
    raw = facts.coerce_section_payload({
        "title": section.title, "uses": section.uses,
        "body": f"示例说明如下。\n\n{fence}\n\n{paragraph}",
    })
    coerced = compiler.Section.model_validate(raw)
    assert f"```python\nprint('GET /items 200')\n```" in coerced.body
    coerced.validate_for(scope)
    prose = [block for block in re.split(r"\n[ \t]*\n", coerced.body.replace(fence, "")) if block.strip()]
    assert len(prose) >= 3
    assert max(len(block) for block in prose) <= 480


def test_section_coercion_keeps_fenced_blank_lines_and_lists_verbatim():
    body = (
        "先阅读下面的示例。\n\n"
        "```python\nfirst = 1\n\nsecond = 2\nprint(first + second)\n```\n\n"
        "- 第一步：运行脚本\n- 第二步：核对输出"
    )
    coerced = facts.coerce_section_payload({"body": body})["body"]
    assert "```python\nfirst = 1\n\nsecond = 2\nprint(first + second)\n```" in coerced
    assert "- 第一步：运行脚本\n- 第二步：核对输出" in coerced


def test_section_coercion_preserves_inline_code_when_splitting_long_prose():
    code = "运行 `python cli.py --input demo/a.log --level ERROR` 后检查 `dir.csv` 的 `args.export` 输出。"
    quoted = "注意 `print(\"你好。世界\")` 的输出规则不能拆开。"
    paragraph = code * 12 + quoted * 6
    coerced = facts.coerce_section_payload({"body": paragraph})["body"]
    assert "`python cli.py --input demo/a.log --level ERROR`" in coerced
    assert "`dir.csv`" in coerced
    assert "`args.export`" in coerced
    assert '`print("你好。世界")`' in coerced
    assert "cli. py" not in coerced and "dir. csv" not in coerced
    assert len([block for block in re.split(r"\n[ \t]*\n", coerced) if block.strip()]) >= 2


def test_quiz_rejects_normalized_duplicate_content():
    scope = course().scope(1)
    activities = spec_for(scope).activities
    with pytest.raises(ValueError, match="选项重复"):
        compiler.Choice(question="哪个选项正确", options=["GET request", "get  request"],
                        correct=0, hint="核对请求", why="检查请求方法")
    activities.challenge.question = activities.quick.question + " "
    with pytest.raises(ValueError, match="变式题重复"):
        activities.validate_for(scope)


def test_programming_construction_lesson_requires_runnable_practice():
    raw = course().model_dump()
    raw["contract"]["subject"] = "Python 编程入门"
    raw["domain"] = facts.domain_profile("Python 编程入门").model_dump()
    raw["plan"]["capabilities"][0]["kind"] = "construction"
    scope = facts.CourseFacts.model_validate(raw).scope(1)
    activities = spec_for(scope).activities
    activities.validate_for(scope)
    activities.apply = activities.apply.model_copy(update={"sample_code": ""})
    with pytest.raises(ValueError, match="sample_code"):
        activities.validate_for(scope)
    network_scope = course().scope(1)
    network = spec_for(network_scope).activities
    network.apply = network.apply.model_copy(update={"sample_code": ""})
    network.validate_for(network_scope)


def test_semantic_review_requires_evidence_from_the_target_field():
    scope = course().scope(1)
    spec = spec_for(scope)
    finding = dict(target="activities", field="apply", perspective="可作答性", blocking=True,
                   evidence="统计 GET 请求", issue="格式需要确认", fix="核对格式")
    review = compiler.Review(findings=[finding, dict(finding, evidence="未出现的要求")])
    with pytest.raises(ValueError, match="逐字引用"):
        review.grounded({"activities": spec.activities})
    with pytest.raises(ValueError, match="指定对象"):
        review.grounded({"explain": spec.explain})
    review.findings.pop()
    assert review.grounded({"activities": spec.activities}).findings[0].blocking
    assert review.grounded({"activities": {"apply": spec.activities.apply}}).findings[0].blocking
    scalar = compiler.Review(findings=[dict(
        target="explain", field="body", perspective="可执行性", blocking=True,
        evidence=compiler.canonical({"body": spec.explain.body})[1:-1],
        issue="格式需要确认", fix="核对格式",
    )])
    assert scalar.grounded({"explain": spec.explain}).findings[0].blocking


def test_result_fields_define_submission_and_grading_together():
    task = spec_for(course().scope(1)).activities.apply
    assert task.expected == "2"
    assert "只提交 GET 数量" in task.submission
    task.outputs.append(compiler.OutputField(name="总数", meaning="记录总数", value="3"))
    assert task.expected == "GET 数量=2\n总数=3"
    assert "GET 数量=<值>\n总数=<值>" in task.submission


def test_tolerance_result_requires_a_single_finite_numeric_output():
    base = dict(instruction="计算", fixture="1", outputs=[{"name": "结果", "meaning": "数值", "value": "1.25"}],
                hint="重试", explanation="结果", answer_policy="tolerance_result", tolerance="0.01")
    compiler.ResultTask(**base)
    base["tolerance"] = "0"
    with pytest.raises(ValueError, match="容差题"):
        compiler.ResultTask(**base)


def test_programming_result_output_must_be_plain_stdout():
    base = dict(
        instruction="运行示例", fixture="无输入", hint="观察打印内容", explanation="程序打印 hello toolbox",
        sample_code='print("hello toolbox")',
        outputs=[{"name": "标准输出", "meaning": "程序打印的内容", "value": "hello toolbox"}],
    )
    task = compiler.ResultTask(**base)
    assert task.expected == "hello toolbox"
    multi = dict(base, outputs=[
        {"name": "output_text", "meaning": "打印内容", "value": "hello toolbox"},
        {"name": "exit_code", "meaning": "退出码", "value": "0"},
    ])
    with pytest.raises(ValueError, match="只能有 1 个字段"):
        compiler.ResultTask(**multi)
    wrapped = dict(base, outputs=[{
        "name": "标准输出", "meaning": "程序打印的内容",
        "value": "output_text=hello toolbox",
    }])
    with pytest.raises(ValueError, match="实际输出为"):
        compiler.ResultTask(**wrapped)
    multiline = dict(
        base, sample_code='print("line one")\nprint("line two")',
        outputs=[{"name": "标准输出", "meaning": "程序逐行打印的内容", "value": "line one\nline two"}],
    )
    assert compiler.ResultTask(**multiline).expected == "line one\nline two"


def test_compile_and_publish(tmp_path):
    course_data = course()
    (tmp_path / facts.FILE).write_bytes(facts.canonical(course_data).encode())
    scope = course_data.scope(1)
    spec = spec_for(scope)
    files = compiler.compile_files(scope, spec)
    assert files == compiler.compile_files(scope, spec)
    page, quiz, lab, solution, source = compiler.paths(1, spec.id)
    task = json.loads(files[quiz])["独立验收"][0]
    for path in (lab, solution):
        assert task["task_id"] in files[path] and task["q"] in files[path]
    assert "#lesson-section-2" in files[page] and "::: quiz L3" in files[page]
    asyncio.run(compiler.publish(tmp_path, course_data, 1, spec))
    assert compiler.verified(tmp_path, 1, spec.id)
    manifest = tmp_path / compiler.manifest_path(spec.id)
    saved_manifest = manifest.read_bytes()
    manifest.unlink()
    assert not compiler.verified(tmp_path, 1, spec.id)
    manifest.write_bytes(saved_manifest)
    facts_file = tmp_path / facts.FILE
    facts_file.write_bytes(b"invalid")
    assert not compiler.verified(tmp_path, 1, spec.id)
    facts_file.write_bytes(facts.canonical(course_data).encode())
    for path in files:
        (tmp_path / path).write_bytes(b"stale")
        assert not compiler.verified(tmp_path, 1, spec.id)
        (tmp_path / path).write_bytes(files[path].encode())
    spec.example.uses = ["request.2"]
    with pytest.raises(ValueError, match="未教授"):
        compiler.compile_files(scope, spec)


def test_failed_publication_keeps_previous_spec(tmp_path, monkeypatch):
    course_data = course()
    (tmp_path / facts.FILE).write_bytes(facts.canonical(course_data).encode())
    spec = spec_for(course_data.scope(1))
    asyncio.run(compiler.publish(tmp_path, course_data, 1, spec))
    original = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert "第 2 课" not in (tmp_path / "lab/README.md").read_text(encoding="utf8")
    replace = compiler.os.replace

    def fail_marker(source, destination):
        if destination == tmp_path / compiler.manifest_path(spec.id):
            raise PermissionError("locked")
        replace(source, destination)

    spec.example.body += "\n这是新版本。"
    monkeypatch.setattr(compiler.os, "replace", fail_marker)
    with pytest.raises(PermissionError, match="locked"):
        asyncio.run(compiler.publish(tmp_path, course_data, 1, spec))
    assert original == {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}
    assert compiler.verified(tmp_path, 1, spec.id)



def test_output_field_value_allows_long_capstone_summary():
    from app import course_compiler as compiler

    value = "\n".join(f"第 {i} 课：完成练习并提交验证记录。" for i in range(1, 131))
    assert len(value) > 2000
    field_model = compiler.OutputField(name="成果记录", meaning="课程练习成果汇总", value=value)
    assert field_model.value == value

def test_explicit_line_count_matches_enumerated_cases():
    import pytest
    from app.course_compiler import _validate_body
    body = "逐行核对日志，坏行 3（空行、缩进 INFO、TRACE、只有级别）。"
    with pytest.raises(ValueError, match="列举"):
        _validate_body(body)
    _validate_body(body.replace("坏行 3", "坏行 4"))
    _validate_body("坏行 3（例如空行、缩进 INFO）。")
