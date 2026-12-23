from __future__ import annotations

import asyncio
import json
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


def test_ungrounded_blocking_review_is_downgraded_to_suggestion(tmp_path, monkeypatch):
    contract = facts.LearningContract(**fixture("contract", {"level": "零基础"}), lessons=2)
    course = facts.CourseFacts(contract=contract, plan=fixture("plan", {"contract": contract}))
    facts.save(tmp_path, course)
    node_id = course.outlines()[0]["id"]
    original_call = course_runtime.Run.call
    ungrounded = compiler.Review(findings=[compiler.Finding(
        target="explain", field="body", perspective="课程质量复核", blocking=True,
        evidence="这句话并没有出现在正文里", issue="疑似矛盾", fix="核对正文",
    )])

    async def review_override(self, provider, role, *args, **kwargs):
        if role == "review":
            return ungrounded
        return await original_call(self, provider, role, *args, **kwargs)

    async def emit(event):
        return None

    monkeypatch.setattr(course_runtime.Run, "call", review_override)
    asyncio.run(course_pipeline.design(
        tmp_path, "demo", node_id, {"provider_id": "fixture", "model": "fixture"}, emit,
    ))

    assert compiler.verified(tmp_path, 1, node_id)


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
