from __future__ import annotations

import asyncio
import json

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


def test_quiz_rejects_normalized_duplicate_content():
    scope = course().scope(1)
    activities = spec_for(scope).activities
    with pytest.raises(ValueError, match="选项重复"):
        compiler.Choice(question="哪个选项正确", options=["GET request", "get  request"],
                        correct=0, hint="核对请求", why="检查请求方法")
    activities.challenge.question = activities.quick.question + " "
    with pytest.raises(ValueError, match="变式题重复"):
        activities.validate_for(scope)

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
