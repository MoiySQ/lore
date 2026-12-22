from __future__ import annotations

import asyncio
from types import SimpleNamespace

from app import course_compiler as compiler, course_facts as facts, course_pipeline
from app import course_runtime, course_validation_runtime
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
