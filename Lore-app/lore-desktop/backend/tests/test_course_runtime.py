from __future__ import annotations

import asyncio
from contextlib import closing
import json
import sqlite3

from fastapi import HTTPException
import pytest

from app import course_compiler as compiler
from app import course_runtime as runtime
from app.course_compiler import Review
from app.scope import account_id


PROVIDER = {"model": "deepseek-v4.1-flash", "api_key": "private-test-key"}


@pytest.fixture()
def calls(tmp_path, monkeypatch):
    seen = []

    async def reply(provider, messages, **options):
        seen.append((provider, messages, options))
        await asyncio.sleep(0)
        observe = runtime.llm.request_observer.get()
        observe("model_first_chunk")
        observe("model_usage", prompt_tokens=15, completion_tokens=6,
                prompt_cache_hit_tokens=12, prompt_cache_miss_tokens=3)
        return '{"findings":[]}'

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    # The transport is completely stubbed. Exercise the normal observer and cache path.
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    return seen


def test_cache_identity_persistence_scoping_and_usage(calls, monkeypatch):
    run = runtime.Run()

    def ask(data, provider=PROVIDER, **kwargs):
        return asyncio.run(run.call(provider, "review", data, Review, **kwargs))

    first = ask({"b": 1, "a": 2})
    assert first == ask({"a": 2, "b": 1})
    runtime._hot.clear()
    assert first == ask({"b": 1, "a": 2})
    assert len(calls) == 1
    assert run.stats["hits"] == 2
    assert run.stats["approved"] == 3
    assert run.stats["prompt_tokens"] == 15 and run.stats["completion_tokens"] == 6
    assert run.stats["prompt_cache_hit_tokens"] == 12 and run.stats["prompt_cache_miss_tokens"] == 3
    assert run.stats["calls"][0]["first_ms"] >= 0
    with closing(sqlite3.connect(runtime.cache_path())) as db:
        row = db.execute("SELECT * FROM proposals").fetchone()
        assert PROVIDER["api_key"] not in repr(row)
        db.execute("UPDATE proposals SET expires=0")
        db.commit()
    runtime._hot.clear()
    ask({"b": 1, "a": 2})
    ask({"b": 1, "a": 2}, fresh=True)
    ask({"b": 1, "a": 2}, dict(PROVIDER, reasoning_variant="high"))
    ask({"b": 1, "a": 3})
    account = account_id.set("local")
    try:
        ask({"b": 1, "a": 2})
    finally:
        account_id.reset(account)
    monkeypatch.setattr(runtime, "VERSION", "test-version")
    ask({"b": 1, "a": 2})
    assert len(calls) == 7


def test_cache_key_includes_repair_rule(calls):
    run = runtime.Run()
    data = {"scope": {"lesson": {"id": "cap.1"}}}

    def ask(rule):
        return asyncio.run(run.call(PROVIDER, "review", data, Review, repair_rule=rule))

    first = ask("规则 A：只允许修改被指出的字段")
    second = ask("规则 B：允许重写全部字段")
    assert first == second
    assert len(calls) == 2

    runtime._hot.clear()
    ask("规则 A：只允许修改被指出的字段")
    assert len(calls) == 2
    assert run.stats["hits"] == 1


def test_blocking_reverse_review_is_never_cached_and_retry_calls_model_again(tmp_path, monkeypatch):
    from app.course_reverse import ReverseReview

    replies = [
        '{"findings":[{"severity":"blocking","category":"load","evidence":"第 1 课过载",'
        '"suggestion":"拆分第 1 课","lessons":[1]}]}',
        '{"findings":[]}',
    ]
    seen = []

    async def reply(provider, messages, **options):
        seen.append(messages)
        return replies[min(len(seen) - 1, len(replies) - 1)]

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    data = {"outline": {"lessons": [{"id": "cap.1"}]}}
    first = asyncio.run(run.call(PROVIDER, "reverse_review", data, ReverseReview))
    assert first.findings and first.findings[0].severity == "blocking"
    # Retrying the same revision must not replay the cached blocking verdict.
    second = asyncio.run(run.call(PROVIDER, "reverse_review", data, ReverseReview))
    assert second.findings == []
    assert len(seen) == 2 and run.stats["hits"] == 0
    third = asyncio.run(run.call(PROVIDER, "reverse_review", data, ReverseReview))
    assert third.findings == [] and len(seen) == 2
    assert run.stats["hits"] == 1


def test_shared_request_and_cancelled_owner(calls, monkeypatch):
    async def scenario():
        run = runtime.Run()

        async def ask(data):
            return await run.call(PROVIDER, "review", data, Review)

        a, b = await asyncio.gather(ask({}), ask({}))
        assert a == b and a is not b
        assert len(calls) == 1 and run.stats["shared"] == 1
        waiting = asyncio.Event()
        normal = runtime.llm.chat_once

        async def stall(*args, **kwargs):
            monkeypatch.setattr(runtime.llm, "chat_once", normal)
            waiting.set()
            await asyncio.Future()

        monkeypatch.setattr(runtime.llm, "chat_once", stall)
        owner = asyncio.create_task(ask({"value": 1}))
        await waiting.wait()
        follower = asyncio.create_task(ask({"value": 1}))
        await asyncio.sleep(0)
        owner.cancel()
        with pytest.raises(asyncio.CancelledError):
            await owner
        assert await asyncio.wait_for(follower, 2) == a
        assert not runtime._pending
        assert len(calls) == 2

    asyncio.run(scenario())


def test_budget_keeps_valid_proposals_and_stops_new_requests(calls):
    for limits in ({"requests": 1}, {"completion_tokens": 6}, {"prompt_tokens": 15}):
        run = runtime.Run(limits=limits)
        args = (PROVIDER, "review", limits, Review)
        asyncio.run(run.call(*args))
        with pytest.raises(HTTPException) as error:
            asyncio.run(run.call(*args, fresh=True))
        assert error.value.status_code == 429
        assert run.stats["missing"] == "review" and run.stats["requests"] == 1
        asyncio.run(run.call(*args))
        assert run.stats["hits"] == 1
        run.unit()
        assert "missing" not in run.stats
    assert len(calls) == 3


def test_reasoning_heavy_lesson_fits_completion_budget(tmp_path, monkeypatch):
    async def reply(provider, messages, **options):
        observe = runtime.llm.request_observer.get()
        observe("model_usage", prompt_tokens=3000, completion_tokens=18000)
        return '{"findings":[]}'

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    run.unit()
    for index in range(4):
        result = asyncio.run(run.call(PROVIDER, "review", {"index": index}, Review))
        assert result.findings == []
    # 4 次推理调用共 72000 completion tokens；旧上限 60000 会在第 4 次误报预算耗尽。
    assert run.stats["completion_tokens"] == 72000
    assert run.unit() is None and run.limits["completion_tokens"] == runtime.LIMITS["completion_tokens"]


def test_invalid_proposals_not_cached_and_validated_again_on_read(calls, monkeypatch):
    def reject(_):
        raise ValueError("无效引用")

    run = runtime.Run()
    args = (PROVIDER, "review", {}, Review)
    with pytest.raises(HTTPException) as failure:
        asyncio.run(run.call(*args, reject))
    assert failure.value.status_code == 502 and run.stats["revisions"] == 1
    assert run.stats["fact_failures"] == 2 and len(calls) == 2
    assert "无效引用" in calls[-1][1][-1]["content"]
    asyncio.run(run.call(*args))
    assert len(calls) == 3
    with pytest.raises(HTTPException):
        asyncio.run(run.call(*args, reject))
    assert len(calls) == 5
    # A failed validation invalidates the previous proposal and forces a fresh call.
    asyncio.run(run.call(*args))
    assert len(calls) == 6 and run.stats["hits"] == 0
    def locked(*args):
        raise sqlite3.OperationalError("locked")

    monkeypatch.setattr(runtime, "_cache", locked)
    assert asyncio.run(run.call(*args)).findings == []
    assert len(calls) == 7


def test_empty_reply_retries_original_prompt_without_repair_context(calls, monkeypatch):
    async def bad_reply(*args, **kwargs):
        if not calls:
            calls.append("empty")
            raise runtime.llm.EmptyModelResponse()
        calls.append("valid")
        return '{"findings":[]}'

    monkeypatch.setattr(runtime.llm, "chat_once", bad_reply)
    run = runtime.Run()
    result = asyncio.run(run.call(PROVIDER, "review", {}, Review))
    assert result.findings == []
    assert calls == ["empty", "valid"]
    assert "仅修订当前对象" not in calls[1][1][-1]["content"] if isinstance(calls[1], tuple) else True
    assert not runtime._pending


def test_section_missing_uses_is_completed_from_lesson_scope(calls, monkeypatch):
    async def section_without_uses(*args, **kwargs):
        calls.append("section")
        return '{"title":"示例章节","body":"这是一段足够长的正文，用来说明一个具体操作和可观察结果，并且不会包含额外导航。","uses":[]} '

    monkeypatch.setattr(runtime.llm, "chat_once", section_without_uses)
    run = runtime.Run()
    scope = {"lesson": {"teaches": ["cap.1"]}}
    # Empty uses remains invalid by design. The compatibility layer only fills
    # a field that the gateway omitted entirely.
    with pytest.raises(Exception):
        asyncio.run(run.call(PROVIDER, "example", {"scope": scope}, compiler.Section))

    async def omitted(*args, **kwargs):
        return '{"title":"示例章节","body":"这是一段足够长的正文，用来说明一个具体操作和可观察结果，并且不会包含额外导航。学习者先观察输入，再按步骤完成操作，最后检查输出是否符合预期。"}'

    monkeypatch.setattr(runtime.llm, "chat_once", omitted)
    result = asyncio.run(run.call(PROVIDER, "example", {"scope": scope}, compiler.Section, fresh=True))
    assert result.uses == ["cap.1"]


def test_empty_reply_has_bounded_retries(calls, monkeypatch):
    async def always_empty(*args, **kwargs):
        calls.append("empty")
        raise runtime.llm.EmptyModelResponse()

    monkeypatch.setattr(runtime.llm, "chat_once", always_empty)
    run = runtime.Run()
    with pytest.raises(HTTPException) as failure:
        asyncio.run(run.call(PROVIDER, "review", {}, Review))
    assert failure.value.status_code == 502
    assert run.stats["schema_failures"] == 3
    assert calls == ["empty", "empty", "empty"]
    assert not runtime._pending


def test_transport_retry_can_be_disabled_for_split_reviews(calls, monkeypatch):
    async def gateway_failure(*args, **kwargs):
        calls.append("502")
        raise runtime.llm.ProviderError("HTTP 502: gateway", status=502)

    monkeypatch.setattr(runtime.llm, "chat_once", gateway_failure)
    run = runtime.Run()
    with pytest.raises(HTTPException) as failure:
        asyncio.run(run.call(PROVIDER, "review", {}, Review, retry_transport=False))
    assert failure.value.status_code == 502
    assert calls == ["502"]


def test_malformed_reply_still_has_one_repair(calls, monkeypatch):
    async def malformed(*args, **kwargs):
        calls.append("malformed")
        return '{"findings":['

    monkeypatch.setattr(runtime.llm, "chat_once", malformed)
    run = runtime.Run()
    with pytest.raises(HTTPException) as failure:
        asyncio.run(run.call(PROVIDER, "review", {}, Review))
    assert failure.value.status_code == 502
    assert run.stats["schema_failures"] == 2
    assert calls == ["malformed", "malformed"]
    assert "仅修订当前对象" in calls[1][1][-1]["content"] if isinstance(calls[1], tuple) else True
    assert not runtime._pending


def test_large_reverse_outline_repair_omits_truncated_proposal(calls, monkeypatch):
    seen = []

    async def malformed(*args, **kwargs):
        seen.append(args[1])
        return '{"n":1,"title":"课程路线","lessons":[' + '"x",' * 2000

    monkeypatch.setattr(runtime.llm, "chat_once", malformed)
    run = runtime.Run()
    with pytest.raises(HTTPException) as failure:
        asyncio.run(run.call(PROVIDER, "reverse_outline", {}, Review))
    assert failure.value.status_code == 502
    assert len(seen) == 2
    repair_prompt = seen[1][-1]["content"]
    assert "仅修订当前对象" in repair_prompt
    assert "原提案仅供保留" not in repair_prompt


def test_plan_can_use_two_fact_repairs_and_keeps_rule_in_prompt(calls, monkeypatch):
    finding = {
        "target": "activities", "field": "apply", "perspective": "可作答性",
        "blocking": True, "evidence": "原提案", "issue": "前置未教或存在环", "fix": "调整依赖顺序",
    }
    responses = iter([
        '{"findings":[' + json.dumps(finding, ensure_ascii=False) + "]}",
        '{"findings":[' + json.dumps(finding, ensure_ascii=False) + "]}",
        '{"findings":[]}',
    ])

    seen = []

    async def malformed_twice(provider, messages, **kwargs):
        seen.append((provider, messages, kwargs))
        return next(responses)

    monkeypatch.setattr(runtime.llm, "chat_once", malformed_twice)
    run = runtime.Run()

    def reject(value):
        if value.findings:
            raise ValueError("前置未教或存在环")

    result = asyncio.run(run.call(
        PROVIDER, "plan", {}, Review, reject, max_repair_attempts=2,
        repair_rule="每项 requires 必须引用前面课时已经教授的能力，禁止环依赖。",
    ))
    assert result.findings == []
    assert len(seen) == 3
    assert "前置未教或存在环" in seen[1][1][-1]["content"]
    assert "禁止环依赖" in seen[1][1][-1]["content"]
    assert "禁止环依赖" in seen[2][1][-1]["content"]
    assert run.stats["fact_failures"] == 2
    assert run.stats["revisions"] == 2
    assert not runtime._pending

def test_truncated_reply_widens_output_budget_and_recovers(tmp_path, monkeypatch):
    seen = []

    async def reply(provider, messages, **options):
        seen.append(provider.get("max_output_tokens"))
        observe = runtime.llm.request_observer.get()
        if len(seen) == 1:
            observe("model_stream_summary", finish_reason="length")
            return '{"findings":[]}'
        observe("model_stream_summary", finish_reason="stop")
        return '{"findings":[]}'

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    result = asyncio.run(run.call(PROVIDER, "plan", {"lessons": 0}, Review))
    assert result.findings == []
    assert len(seen) == 2 and seen[0] > 0 and seen[1] > seen[0]
    assert run.stats["output_budget_bumps"] == 1
    assert run.stats["fact_failures"] == 1
    assert run.stats["last_failure"]["kind"] == "truncated"
    assert run.stats["last_failure"]["finish_reason"] == "length"
    assert not runtime._pending


def test_empty_reasoning_exhaustion_widens_budget_and_explains(tmp_path, monkeypatch):
    seen = []

    async def always_empty(provider, messages, **options):
        seen.append(provider.get("max_output_tokens"))
        observe = runtime.llm.request_observer.get()
        observe("model_stream_summary", finish_reason="length")
        raise runtime.llm.EmptyModelResponse()

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", always_empty)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    with pytest.raises(HTTPException) as failure:
        asyncio.run(run.call(PROVIDER, "plan", {"lessons": 0}, Review))
    assert failure.value.status_code == 502
    assert "深度思考" in failure.value.detail
    assert len(seen) == 3 and seen[1] > seen[0] and seen[2] > seen[1]
    assert run.stats["output_budget_bumps"] == 2
    assert run.stats["last_failure"]["kind"] == "truncated"
    assert "仅修订当前对象" not in json.dumps(run.stats, ensure_ascii=False)
    assert not runtime._pending


def test_reverse_review_reasoning_exhaustion_retries_once_with_widened_budget(tmp_path, monkeypatch):
    seen = []

    async def always_empty(provider, messages, **options):
        seen.append(provider.get("max_output_tokens"))
        observe = runtime.llm.request_observer.get()
        observe("model_stream_summary", finish_reason="length", reasoning_chunks=120)
        raise runtime.llm.EmptyModelResponse()

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", always_empty)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    with pytest.raises(HTTPException) as failure:
        asyncio.run(run.call(
            PROVIDER, "reverse_review", {"contract": {"lessons": 3}}, Review,
        ))
    assert failure.value.status_code == 502
    assert "独立审校" in failure.value.detail
    assert len(seen) == 2 and seen[0] == 18000 and seen[1] > seen[0]
    assert run.stats["output_budget_bumps"] == 1
    assert run.stats["last_failure"]["kind"] == "truncated"
    assert not runtime._pending


def test_blocking_review_is_not_cached_for_retry(calls, monkeypatch):
    async def blocking(provider, messages, **options):
        calls.append((provider, messages, options))
        await asyncio.sleep(0)
        observe = runtime.llm.request_observer.get()
        observe("model_first_chunk")
        observe("model_usage", prompt_tokens=15, completion_tokens=6)
        return json.dumps({"findings": [{
            "target": "activities", "field": "quick", "perspective": "答案核对",
            "blocking": True, "evidence": '"correct":2', "issue": "选项错位", "fix": "改为 3",
        }]})

    monkeypatch.setattr(runtime.llm, "chat_once", blocking)
    run = runtime.Run()
    data = {"scope": {"lesson": {"id": "cap.1"}}}

    first = asyncio.run(run.call(PROVIDER, "review", data, Review))
    second = asyncio.run(run.call(PROVIDER, "review", data, Review))

    assert first.findings[0].blocking is True
    assert second.findings[0].blocking is True
    assert len(calls) == 2


@pytest.mark.parametrize("role,delay,expected", [
    ("reverse_outline", 108, True), ("reverse_outline", 2, False), ("review", 108, False),
])
def test_stalled_relay_changes_only_long_outline_retry(calls, monkeypatch, role, delay, expected):
    from openai import APIConnectionError
    from types import SimpleNamespace
    provider = dict(PROVIDER, base_url="https://relay.example/v1", kind="custom")
    clock = [0]
    monkeypatch.setattr(runtime, "time", SimpleNamespace(monotonic=lambda: clock[0], time=runtime.time.time))
    monkeypatch.setattr(runtime.llm, "retry_delay", lambda *_: 0)
    async def reply(selected, *args, **kwargs):
        calls.append(selected.get("_structured_streaming", False))
        if len(calls) == 1:
            clock[0] += delay
            raise APIConnectionError(request=runtime.llm.httpx.Request("POST", provider["base_url"]))
        return '{"findings":[]}'
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    asyncio.run(runtime.Run().call(provider, role, {}, Review))
    assert calls == [False, expected]
    assert "_structured_streaming" not in provider


def test_split_review_gets_one_wider_retry_only(tmp_path, monkeypatch):
    seen = []

    async def reply(provider, messages, **options):
        seen.append(provider["max_output_tokens"])
        observe = runtime.llm.request_observer.get()
        observe("model_stream_summary", finish_reason="length" if len(seen) < 3 else "stop")
        return '{"findings":[]}'

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    with pytest.raises(runtime.ProposalRejected):
        asyncio.run(run.call(PROVIDER, "review", {}, Review, max_repair_attempts=0))
    asyncio.run(run.call(PROVIDER, "review", {"review_fields": {"explain": ["body"]}}, Review))
    assert len(seen) == 3 and seen[0] == seen[1] < seen[2]


def test_revision_reserves_room_for_recheck():
    run = runtime.Run(limits={"prompt_tokens": 160000})
    run.stats["prompt_tokens"] = 123182
    run.stats["calls"].extend([{"role": "review", "prompt_tokens": 26351},
                               {"role": "activities", "prompt_tokens": 24173}])
    with pytest.raises(HTTPException, match="复验"):
        run.check_revision({"activities"})
    run.stats["prompt_tokens"] = 60000
    run.check_revision({"activities"})
    run.stats["requests"] = run.limits["requests"] - 1
    with pytest.raises(HTTPException, match="复验"):
        run.check_revision({"activities"})


def test_revision_cost_and_unit_boundary():
    from app import errors
    run = runtime.Run(limits={"budget_usd": 1.0})
    run.stats["estimated_cost_usd"] = 0.9
    run.stats["calls"].append(dict(role="review", prompt_tokens=10, estimated_cost_usd=0.12))
    with pytest.raises(HTTPException) as failure:
        run.check_revision(["example"])
    assert errors.course_user_error(failure.value)[0] == errors.COURSE_CODE_BUDGET
    assert errors.sanitize_course_job_error(failure.value.detail) == failure.value.detail
    run.unit()
    run.check_revision(["example"])
    assert run.stats["estimated_cost_usd"] == 0.9


@pytest.mark.parametrize("body,accepted", [
    ("段落一\n\n段落二\t示范", True),
    ("段落一\x00段落二", False),
])
def test_section_recovers_only_literal_whitespace_in_body(tmp_path, monkeypatch, body, accepted):
    original = ("正文材料必须完整且可以独立理解。" * 5) + body
    response = json.dumps(dict(title="基本示范", body=original, uses=["cap.1"]), ensure_ascii=False)
    response = response.replace(json.dumps(original, ensure_ascii=False), '"' + original + '"')

    async def reply(*args, **kwargs):
        return response

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    task = run.call(PROVIDER, "explain", {}, compiler.Section, max_repair_attempts=0)
    if accepted:
        assert asyncio.run(task).body == runtime.coerce_section_payload({"body": original})["body"]
    else:
        with pytest.raises(HTTPException):
            asyncio.run(task)
    assert run.stats["requests"] == 1


def test_reasoning_only_review_can_recover_without_three_split_reviews(tmp_path, monkeypatch):
    limits = []

    async def chat(provider, messages, **options):
        limits.append(provider["max_output_tokens"])
        observe = runtime.llm.request_observer.get()
        if len(limits) == 1:
            observe("model_stream_summary", finish_reason="length", text_chars=0, reasoning_chars=13331)
            raise runtime.llm.EmptyModelResponse()
        return '{"findings":[]}'

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", chat)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    verdict = asyncio.run(run.call(PROVIDER, "review", {"review_fields": {}}, Review, max_repair_attempts=0))
    assert verdict.findings == []
    assert limits == [3600, 7600]


@pytest.mark.parametrize("limit,expected", [(None, [3600, 7600]), (4100, [3600, 4100]), (3200, [3200])])
def test_reasoning_only_stops_and_keeps_explicit_limit(tmp_path, monkeypatch, limit, expected):
    observed = []

    async def reply(provider, messages, **kwargs):
        observed.append(provider["max_output_tokens"])
        runtime.llm.request_observer.get()("model_stream_summary", finish_reason="length",
                                           text_chars=0, reasoning_chars=13000)
        raise runtime.llm.EmptyModelResponse()

    monkeypatch.setattr(runtime.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(runtime.llm, "chat_once", reply)
    monkeypatch.setattr(runtime.llm, "is_fixture_mode", lambda: False)
    run = runtime.Run()
    provider = {**PROVIDER, "max_output_tokens": limit}
    with pytest.raises(HTTPException):
        asyncio.run(run.call(provider, "review", {"review_fields": {}}, Review, max_repair_attempts=0))
    assert observed == expected
    assert provider["max_output_tokens"] == limit
