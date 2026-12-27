from __future__ import annotations

import asyncio
import json
import pytest
from types import SimpleNamespace

from app import course_compiler as compiler, course_facts as facts, course_pipeline
from app import course_fixtures, course_runtime, course_validation_runtime
from app.course_fixtures import fixture


def test_validation_failure_triggers_directed_activity_repair(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]

    original_validate = course_validation_runtime.validate_lesson_spec
    original_call = course_runtime.Run.call
    calls: list[str] = []
    events: list[dict] = []
    state = {"checks": 0}

    def flaky_validate(base, subject, node_id, spec, *args, **kwargs):
        state["checks"] += 1
        if state["checks"] == 1:
            bad = SimpleNamespace(
                id=f"{node_id}-example",
                activities=SimpleNamespace(apply=SimpleNamespace(
                    sample_code='print("hello toolbox")',
                    expected="output_text=hello toolbox",
                    outputs=None,
                )),
            )
            return original_validate(base, subject, node_id, bad)
        return original_validate(base, subject, node_id, spec, *args, **kwargs)

    async def record_call(self, provider, role, *args, **kwargs):
        calls.append(role)
        return await original_call(self, provider, role, *args, **kwargs)

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(course_pipeline.course_validation_runtime, "validate_lesson_spec", flaky_validate)
    monkeypatch.setattr(course_runtime.Run, "call", record_call)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert state["checks"] == 2
    assert calls.count("activities") == 2
    assert any(event.get("event") == "retry" and event.get("code") == "local_revision" for event in events)
    assert compiler.verified(tmp_path, 1, node_id)


def test_ungrounded_blocking_review_cannot_certify_a_lesson(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_fixture = course_fixtures.fixture
    ungrounded = compiler.Review(findings=[compiler.Finding(
        target="explain", field="body", perspective="课程质量复核", blocking=True,
        evidence="这句话并没有出现在正文里", issue="疑似矛盾", fix="核对正文",
    )])

    def review_override(role, data):
        if role == "review":
            return ungrounded.model_dump()
        return original_fixture(role, data)

    async def emit(event):
        return None

    monkeypatch.setattr(course_fixtures, "fixture", review_override)
    monkeypatch.setattr(course_runtime.config, "DATA_DIR", tmp_path)
    with pytest.raises(course_runtime.ProposalRejected, match="逐字引用"):
        asyncio.run(course_pipeline.design(
            tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
        ))
    assert not compiler.verified(tmp_path, 1, node_id)


def test_review_receives_zero_based_answer_key(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_call = course_runtime.Run.call
    captured = {}

    async def capture_review(self, provider, role, data, *args, **kwargs):
        if role == "review":
            captured["data"] = data
        return await original_call(self, provider, role, data, *args, **kwargs)

    async def emit(event):
        return None

    monkeypatch.setattr(course_runtime.Run, "call", capture_review)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert compiler.verified(tmp_path, 1, node_id)
    data = captured["data"]
    quick = data["activities"].quick
    assert data["answer_key"]["quick"] == {
        "index_base": 0,
        "correct_index": quick.correct,
        "correct_option": quick.options[quick.correct],
    }
    assert "从 0 开始的下标" in data["rubric"]


def test_noop_activity_repair_is_rejected_and_retried(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_fixture = course_fixtures.fixture
    state = {"activities_calls": 0, "review_calls": 0, "captured": None, "repaired": False, "repair_attempts": 0}

    def controlled_fixture(role, data):
        if role == "activities":
            state["activities_calls"] += 1
            if "repair" in data:
                state["repair_attempts"] += 1
                if state["repair_attempts"] == 1:
                    # 模拟模型原样返回修订对象：本地校验应拒绝并要求重试。
                    return json.loads(json.dumps(state["captured"]))
                revised = json.loads(json.dumps(state["captured"]))
                revised["apply"]["instruction"] = revised["apply"]["instruction"] + "（按复核意见修订）"
                revised["apply"]["sample_code"] = revised["apply"]["sample_code"] + "\n# revised\n"
                state["repaired"] = True
                return revised
            result = original_fixture(role, data)
            state["captured"] = json.loads(json.dumps(result))
            return result
        if role == "review":
            state["review_calls"] += 1
            if state["repaired"]:
                return {"findings": []}
            acts = data["activities"]
            apply = acts.get("apply") if isinstance(acts, dict) else acts.apply
            instruction = apply.get("instruction") if isinstance(apply, dict) else apply.instruction
            evidence = (instruction or "")[:10]
            return {"findings": [{
                "target": "activities", "field": "apply", "perspective": "课程质量复核",
                "blocking": True, "evidence": evidence, "issue": "参考实现未完成题面要求",
                "fix": "修订 apply，补齐参考实现与输出",
            }]}
        return original_fixture(role, data)

    async def emit(event):
        return None

    monkeypatch.setattr(course_fixtures, "fixture", controlled_fixture)
    monkeypatch.setattr(course_runtime, "cache", lambda key, entry=None: None)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert state["repair_attempts"] == 2
    assert state["activities_calls"] == 3
    assert state["repaired"]
    assert compiler.verified(tmp_path, 1, node_id)


def test_noop_example_repair_is_rejected_and_retried(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_fixture = course_fixtures.fixture
    state = {"example_calls": 0, "review_calls": 0, "captured": None, "repaired": False, "repair_attempts": 0}

    def controlled_fixture(role, data):
        if role == "example":
            state["example_calls"] += 1
            if "repair" in data:
                state["repair_attempts"] += 1
                if state["repair_attempts"] == 1:
                    # 模拟模型原样返回：本地校验应拒绝并要求重试。
                    return json.loads(json.dumps(state["captured"]))
                revised = json.loads(json.dumps(state["captured"]))
                revised["body"] = revised["body"] + "\n\n（已按复核意见修订示例。）"
                state["repaired"] = True
                return revised
            result = original_fixture(role, data)
            state["captured"] = json.loads(json.dumps(result))
            return result
        if role == "review":
            state["review_calls"] += 1
            if state["repaired"]:
                return {"findings": []}
            example = data.get("example") or state["captured"]
            body = example.get("body") if isinstance(example, dict) else example.body
            return {"findings": [{
                "target": "example", "field": "body", "perspective": "课程质量复核",
                "blocking": True, "evidence": body[:12],
                "issue": "示例的路径解析与题面要求不一致",
                "fix": "真实修订示例正文，使其与当前 tasks 的交付约定一致",
            }]}
        return original_fixture(role, data)

    async def emit(event):
        return None

    monkeypatch.setattr(course_fixtures, "fixture", controlled_fixture)
    monkeypatch.setattr(course_runtime, "cache", lambda key, entry=None: None)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert state["repair_attempts"] == 2
    assert state["example_calls"] == 3
    assert state["repaired"]
    assert compiler.verified(tmp_path, 1, node_id)


def test_cross_section_finding_can_revise_the_correct_sibling(tmp_path, monkeypatch):
    """复核误指正确的一侧时，以任务为权威同时重看两段课文，而不是死重试。"""
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_fixture = course_fixtures.fixture
    state = {"review_calls": 0, "sibling_calls": [], "initial": {}, "reconciled": False}

    def controlled_fixture(role, data):
        if role in ("explain", "example"):
            if "sibling" in data:
                state["sibling_calls"].append(role)
                original = data["original"]
                revised = (
                    original.model_dump(mode="json") if hasattr(original, "model_dump")
                    else json.loads(json.dumps(original))
                )
                if role == "explain":
                    # 被点名的是 example，但真正与 tasks 矛盾的是 explain。
                    revised["body"] = revised["body"] + "\n\n（跨段修订：空目录时以 task 的标准答案为准。）"
                    state["reconciled"] = True
                return revised
            result = original_fixture(role, data)
            state["initial"][role] = json.loads(json.dumps(result))
            return result
        if role == "review":
            state["review_calls"] += 1
            if state["reconciled"]:
                assert "explain" in data and "example" in data
                return {"findings": []}
            body = state["initial"]["example"]["body"]
            return {"findings": [{
                "target": "example", "field": "body", "perspective": "课程质量复核",
                "blocking": True, "evidence": body[:12],
                "issue": "示例与讲解对空目录的输出描述矛盾",
                "fix": "使示例与讲解保持一致",
            }]}
        return original_fixture(role, data)

    async def emit(event):
        return None

    monkeypatch.setattr(course_fixtures, "fixture", controlled_fixture)
    monkeypatch.setattr(course_runtime, "cache", lambda key, entry=None: None)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert sorted(state["sibling_calls"]) == ["example", "explain"]
    assert state["review_calls"] == 2
    assert state["reconciled"]
    assert compiler.verified(tmp_path, 1, node_id)


def test_activity_finding_can_revise_related_field(tmp_path, monkeypatch):
    """验收命令在 assessment 里，缺陷却在 apply.sample_code；修订必须能落到 apply。"""
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_fixture = course_fixtures.fixture
    state = {"activities_calls": 0, "review_calls": 0, "captured": None, "repaired": False, "repair_attempts": 0}

    def controlled_fixture(role, data):
        if role == "activities":
            state["activities_calls"] += 1
            if "repair" in data:
                state["repair_attempts"] += 1
                revised = json.loads(json.dumps(state["captured"]))
                # 只修 apply；assessment 在文本上仍与原来一致。原实现会丢弃这处修改。
                revised["apply"]["sample_code"] = revised["apply"]["sample_code"] + "\n# --output supported\n"
                state["captured"] = revised
                state["repaired"] = True
                return revised
            result = original_fixture(role, data)
            state["captured"] = json.loads(json.dumps(result))
            return result
        if role == "review":
            state["review_calls"] += 1
            if state["repaired"]:
                return {"findings": []}
            acts = data["activities"]
            assessment = acts.get("assessment") if isinstance(acts, dict) else acts.assessment
            instruction = (
                assessment.get("instruction") if isinstance(assessment, dict)
                else assessment.instruction
            )
            return {"findings": [{
                "target": "activities", "field": "assessment", "perspective": "课程质量复核",
                "blocking": True, "evidence": (instruction or "")[:12],
                "issue": "apply 的 sample_code 只定义 --input-dir 与 --level，没有 --output，验收命令无法执行",
                "fix": "给 apply 的 sample_code 增加 --output 参数并写出 CSV，使验收命令与参考实现一致",
            }]}
        return original_fixture(role, data)

    async def emit(event):
        return None

    monkeypatch.setattr(course_fixtures, "fixture", controlled_fixture)
    monkeypatch.setattr(course_runtime, "cache", lambda key, entry=None: None)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert state["repair_attempts"] == 1
    assert state["repaired"]
    assert "# --output supported" in state["captured"]["apply"]["sample_code"]
    assert compiler.verified(tmp_path, 1, node_id)


def test_review_rounds_can_fix_activities_then_example(tmp_path, monkeypatch):
    """先修参考实现、再修验收口径、最后修示例：三轮真实问题不能被 2 轮上限截断。"""
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_fixture = course_fixtures.fixture
    state = {
        "review_calls": 0, "activity_repairs": 0, "example_repairs": 0,
        "activities": None, "example": None,
    }

    def field(obj, name):
        return obj.get(name) if isinstance(obj, dict) else getattr(obj, name)

    def controlled_fixture(role, data):
        if role == "activities":
            if "repair" in data:
                state["activity_repairs"] += 1
                revised = json.loads(json.dumps(state["activities"]))
                if state["activity_repairs"] == 1:
                    revised["apply"]["instruction"] += "（补齐参考实现的输出说明）"
                else:
                    revised["assessment"]["instruction"] += "（对齐验收命令与参考实现）"
                state["activities"] = revised
                return revised
            result = original_fixture(role, data)
            state["activities"] = json.loads(json.dumps(result))
            return result
        if role == "example":
            if "repair" in data:
                state["example_repairs"] += 1
                revised = json.loads(json.dumps(state["example"]))
                revised["body"] += "\n\n（示例已按题面修订。）"
                state["example"] = revised
                return revised
            result = original_fixture(role, data)
            state["example"] = json.loads(json.dumps(result))
            return result
        if role == "review":
            state["review_calls"] += 1
            phase = state["review_calls"]
            if phase == 1:
                evidence = field(state["activities"], "apply")["instruction"][:10]
                return {"findings": [{
                    "target": "activities", "field": "apply", "perspective": "课程质量复核",
                    "blocking": True, "evidence": evidence,
                    "issue": "参考实现与题面要求不一致",
                    "fix": "修订 apply 的实现与输出，使其符合题面要求",
                }]}
            if phase == 2:
                evidence = field(state["activities"], "assessment")["instruction"][:12]
                return {"findings": [{
                    "target": "activities", "field": "assessment", "perspective": "课程质量复核",
                    "blocking": True, "evidence": evidence,
                    "issue": "apply 的参考实现与 assessment 验收命令冲突",
                    "fix": "同步修订 apply 与 assessment，使验收命令与参考实现一致",
                }]}
            if phase == 3:
                body = field(data["example"], "body")
                return {"findings": [{
                    "target": "example", "field": "body", "perspective": "课程质量复核",
                    "blocking": True, "evidence": body[:12],
                    "issue": "示例正文与题面要求不一致",
                    "fix": "修订示例正文，使其符合题面与参考实现",
                }]}
            return {"findings": []}
        return original_fixture(role, data)

    async def emit(event):
        return None

    monkeypatch.setattr(course_fixtures, "fixture", controlled_fixture)
    monkeypatch.setattr(course_runtime, "cache", lambda key, entry=None: None)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert state["activity_repairs"] == 2
    assert state["example_repairs"] == 1
    assert state["review_calls"] == 4
    assert compiler.verified(tmp_path, 1, node_id)

def test_previous_opening_only_uses_previous_lesson(tmp_path):
    rows = [{"id": "cap.1"}, {"id": "cap.2"}]
    assert course_pipeline.previous_opening(tmp_path, 1, rows) == ""
    lessons = tmp_path / "lessons"
    lessons.mkdir()
    (lessons / "0001-cap.1.md").write_text("---\ntitle: 日志\n---\n\n## 开始\n\n假设你有日志。\n\n下一段", encoding="utf-8")
    assert course_pipeline.previous_opening(tmp_path, 2, rows) == "假设你有日志。"


def test_failed_citation_can_be_cleared_by_clean_split_review(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original = course_fixtures.fixture
    checked = set()

    def reply(role, data):
        if role != "review":
            return original(role, data)
        if data["review_fields"]:
            checked.update(data["review_fields"])
            return {"findings": []}
        return {"findings": [dict(target="explain", field="body", perspective="复核",
            blocking=True, evidence="不存在的引文", issue="待核对", fix="检查原文")]}

    async def emit(event):
        assert event.get("code") != "local_revision"

    monkeypatch.setattr(course_runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(course_fixtures, "fixture", reply)
    asyncio.run(course_pipeline.design(tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit))
    assert checked == {"activities", "explain", "example"}
    assert compiler.verified(tmp_path, 1, node_id)


def test_repair_cycle_stops_before_another_edit(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original = course_fixtures.fixture
    repairs = []

    def reply(role, data):
        if role == "review":
            return {"findings": [dict(target="explain", field="body", perspective="复核",
                blocking=True, evidence=data["explain"].body[:12], issue="示例条件冲突", fix="核对示例条件")]}
        if role == "explain" and "repair" in data:
            section = data["original"].model_dump()
            repairs.append(section["body"])
            section["body"] = repairs[0] + ("\n\n这是第二版。" if len(repairs) == 1 else "")
            return section
        return original(role, data)

    async def emit(event):
        pass

    monkeypatch.setattr(course_runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(course_fixtures, "fixture", reply)
    with pytest.raises(course_runtime.HTTPException, match="已停止重复修改"):
        asyncio.run(course_pipeline.design(tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit))
    assert len(repairs) == 2
    assert not compiler.verified(tmp_path, 1, node_id)


@pytest.mark.parametrize("matching", [True, False])
def test_review_uses_only_course_bound_source_excerpts(tmp_path, monkeypatch, matching):
    from types import SimpleNamespace
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    original = course_fixtures.fixture
    seen = []
    chunk = {"url": "https://example.org/manual", "text": "观察记录不能推断未给出的条件。", "source_type": "official"}
    research = SimpleNamespace(evidence_hash=lambda: course.research_hash if matching else "stale",
                               model_context=lambda: {"evidence_chunks": [chunk], "device": "unrelated"})
    monkeypatch.setattr(course_pipeline.course_research, "load", lambda _: research)
    monkeypatch.setattr(course_runtime.config, "DATA_DIR", tmp_path)

    def reply(role, data):
        if role == "review":
            seen.append(data.get("research", {}).get("evidence_chunks", []))
            assert "device" not in data.get("research", {})
        return original(role, data)

    async def emit(event):
        pass

    monkeypatch.setattr(course_fixtures, "fixture", reply)
    asyncio.run(course_pipeline.design(tmp_path, "demo", course.outlines()[0]["id"],
        {"provider_id": "fixture", "model": "fixture"}, emit))
    assert seen == [[chunk] if matching else []]


def test_incompatible_reference_is_fixed_before_section_writers(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    original = course_fixtures.fixture
    roles = []

    def reply(role, data):
        roles.append(role)
        proposal = original(role, data)
        if role == "activities" and len(roles) == 1:
            proposal["apply"]["sample_code"] = "int main(void) { return 0; }"
        return proposal

    async def emit(event):
        pass

    monkeypatch.setattr(course_runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(course_fixtures, "fixture", reply)
    asyncio.run(course_pipeline.design(tmp_path, "demo", course.outlines()[0]["id"],
        {"provider_id": "fixture", "model": "fixture"}, emit))
    assert roles[:2] == ["activities", "activities"]
    assert roles.count("explain") == roles.count("example") == roles.count("review") == 1
