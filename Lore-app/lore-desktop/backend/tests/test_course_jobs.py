from __future__ import annotations

import asyncio
import json
import sqlite3
import threading
import time
from uuid import uuid4

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app import course_compiler, course_facts, course_fixtures, course_jobs, course_planning, course_runtime, errors, runtime_log
from app import learning_activity
from app.desktop_app import app
from app.tools import ToolContext, _tool_check_numeric_example


@pytest.fixture(autouse=True)
def isolated_jobs(monkeypatch, tmp_path):
    monkeypatch.setattr(course_jobs, "database_path", lambda: tmp_path / "jobs.sqlite3")
    monkeypatch.setattr(course_runtime, "cache_path", lambda: tmp_path / "cache.sqlite3")


def wait_for_job(client, status, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        job = client.get("/api/course-jobs").json()
        if job and job["status"] == status:
            return job
        if job and job["status"] in {"cancelled", "failed", "ready"}:
            raise AssertionError(f"Expected {status}, got {job['status']}: {job['error']}")
        time.sleep(0.05)
    raise AssertionError(f"Expected {status}, last job was {job}")


def enqueue(client, goal="学习网络原理，共2课", **options):
    path = f"/api/course-jobs/{uuid4()}"
    result = client.put(path, json={"goal": goal, "web_search": False, **options})
    assert result.status_code == 202, result.text
    return path


def course_dir(slug):
    return course_jobs.config.DATA_DIR / "local" / "workspace" / ".learning" / "subjects" / slug


def test_initialize_adds_missing_columns_to_existing_jobs_database(monkeypatch, tmp_path):
    current = tmp_path / "course-jobs.sqlite3"
    monkeypatch.setattr(course_jobs, "database_path", lambda: current)
    with sqlite3.connect(current) as db:
        db.execute(
            """CREATE TABLE course_jobs (
                uid TEXT NOT NULL, id TEXT NOT NULL,
                goal TEXT NOT NULL, level TEXT NOT NULL, created REAL NOT NULL,
                status TEXT NOT NULL, stage TEXT NOT NULL, error TEXT NOT NULL DEFAULT '',
                PRIMARY KEY (uid, id)
            )"""
        )
        db.commit()

    course_jobs.initialize()

    with sqlite3.connect(current) as db:
        columns = {row[1] for row in db.execute("PRAGMA table_info(course_jobs)")}
    assert {"slug", "node_id", "model_ref", "retry_model_ref", "web_search",
            "milestone", "all_lessons", "completed_lessons", "depth", "contract",
            "metrics", "regenerate", "last_attempt"} <= columns


def test_summary_is_cross_course_and_retry_keeps_original_creation_time():
    # Course jobs are exposed by the desktop runtime.  The compatibility
    # ``app.main`` fixture intentionally omits the persistent job scheduler.
    with TestClient(app) as client:
        first = enqueue(client)
        running = client.get(first).json()
        original_created = running["created_at"]
        client.post(first + "/cancel")
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            cancelled = client.get(first).json()
            # The fixture provider can finish a tiny two-lesson course before
            # the cancellation request reaches the worker. A completed job is
            # already terminal and must preserve the same creation timestamp.
            if cancelled["status"] in {"cancelled", "ready"}:
                break
            time.sleep(0.05)
        else:
            raise AssertionError(f"任务未在预期时间内停止：{cancelled}")
        retried = client.post(first + "/retry").json()
        assert retried["created_at"] == original_created
        assert retried["last_attempt_at"] >= original_created
        summary = client.get("/api/course-jobs/summary?limit=10").json()
        assert summary["items"][0]["id"] == running["id"]
        assert summary["items"][0]["created_at"] == original_created


def test_course_job_status_transitions_have_explicit_boundaries():
    assert course_jobs.validate_status_transition("queued", "running")
    assert course_jobs.validate_status_transition("running", "cancelling")
    assert course_jobs.validate_status_transition("failed", "queued")
    assert course_jobs.validate_status_transition("cancelled", "queued")
    assert not course_jobs.validate_status_transition("ready", "running")
    assert not course_jobs.validate_status_transition("ready", "queued")
    with pytest.raises(ValueError, match="非法课程任务状态转换"):
        course_jobs.require_status_transition("ready", "running")


def test_completed_lesson_prefix_stops_at_first_invalid_lesson():
    nodes = [{"id": "lesson.001"}, {"id": "lesson.002"}, {"id": "lesson.003"}]

    assert course_jobs.completed_lesson_prefix(
        nodes, 3, lambda index, node: index != 2
    ) == 1
    assert course_jobs.completed_lesson_prefix(
        nodes, 2, lambda index, node: True
    ) == 2


def test_distinct_course_domains_publish_and_grade_independently():
    paths = []
    with TestClient(app) as client:
        for domain, scenario in course_fixtures.SCENARIOS.items():
            enqueue(client, scenario["goal"], all_lessons=True)
            ready = wait_for_job(client, "ready")
            course = ready["course"]
            slug = course["target"]["slug"]
            facts = course_facts.load(course_dir(slug))
            assert facts.domain.domain_id == domain
            assert facts.contract.subject == scenario["subject"]
            outlines = facts.outlines()
            assert len(outlines) == 2
            for index, (row, lesson) in enumerate(zip(outlines, scenario["lessons"]), 1):
                title, _, sample, answer = lesson
                assert row["title"] == title
                assert course_compiler.verified(course_dir(slug), index, row["id"], facts, outlines=outlines)
                path = f"/api/courses/{slug}/nodes/{row['id']}"
                reading = client.get(path + "/reading").json()
                assert scenario["examples"][index - 1] in reading["markdown"]
                practice = client.get(path + "/practice-state").json()
                assert [item["kind"] for item in practice["items"]][:3] == ["客观题", "运行结果", "客观题"]
                assert bool(practice["checkpoint"]) == (index == 2)
                item = practice["items"][1]
                assert sample in item["q"]
                assert "expected_output" not in item
                result = client.put(path + "/practice-submission", json={
                    "operation": str(uuid4()), "version": practice["version"], "question": item["id"],
                    "value": answer, "expected_revision": practice["drafts"][item["id"]]["revision"],
                })
                assert result.is_success, result.text
                assert result.json()["result"]["feedback"]["correct"]
                paths.append((path, practice["version"], item["id"], answer))
        for path, version, item, answer in paths:
            state = client.get(path + "/practice-state").json()
            assert state["version"] == version
            assert state["results"][item]["answer"] == answer


def test_interview_clarifies_without_creating_a_job():
    with TestClient(app) as client:
        url = "/api/course-jobs/interview"
        question = client.post(url, json={"goal": "学 Python"}).json()
        assert question["question"] and len(set(question["choices"])) >= 2
        assert question["contract"] is None
        for answer in (question["choices"][0], "独立交付可测试的日志工具"):
            result = client.post(url, json={"goal": "学 Python", "level": "零基础",
                "turns": [{"question": question["question"], "answer": answer}]}).json()
            assert answer in result["summary"] and result["level"] == "零基础"
            assert not result["question"] and not result["choices"]
            assert result["contract"]["level"] == "零基础"
        assert client.get("/api/course-jobs").json() is None


def test_interview_ends_repeated_question_and_rejects_empty_choices(monkeypatch):
    async def repeat(*args, **kwargs):
        return '{"summary":"学做报表","question":"要做什么？","choices":["图表"," 图表 "],"level":"自动判断"}'

    monkeypatch.setattr(course_jobs.llm, "chat_once", repeat)
    with TestClient(app) as client:
        url = "/api/course-jobs/interview"
        assert client.post(url, json={"goal": "学报表"}).status_code == 502
        reply = client.post(url, json={"goal": "学报表", "turns": [
            {"question": "要做什么？", "answer": "统计"}]}).json()
        assert not reply["question"] and not reply["choices"] and reply["contract"]


def test_confirmed_contract_is_saved_and_part_of_request_identity():
    with TestClient(app) as client:
        reply = client.post("/api/course-jobs/interview", json={"goal": "学习网络原理", "turns": [
            {"question": "希望达成什么目标？", "answer": "诊断请求"}]}).json()
        contract = dict(reply["contract"], environment="仅限离线浏览器", subject="自定义请求诊断", lessons=3)
        path = enqueue(client, reply["summary"], contract=contract)
        ready = wait_for_job(client, "ready")
        course = ready["course"]
        assert course["name"] == contract["subject"]
        assert course["contract"]["environment"] == contract["environment"]
        assert ready["metrics"]["planning_requests"] == 3
        assert ready["metrics"]["planning_strategy"] == "reverse"
        assert len(course["outline"]) == 3
        assert course["capabilities"] and course["milestones"] and course["final_checks"] == [1, 2, 3]
        assert course["outline"][1]["requires"] == course["outline"][0]["teaches"]
        assert course["outline"][-1]["checkpoint"]["evidence"]
        saved = course_facts.load(course_dir(course["target"]["slug"]))
        assert saved.contract.model_dump() == course["contract"]
        payload = {"goal": reply["summary"], "contract": contract, "web_search": False}
        assert client.put(path, json=payload).json()["id"] == ready["id"]
        contract["subject"] = "不同的交付"
        assert client.put(path, json=payload).status_code == 409


def test_contract_update_invalidates_only_the_affected_lesson():
    with TestClient(app) as client:
        enqueue(client, all_lessons=True)
        job = wait_for_job(client, "ready")
        slug = job["course"]["target"]["slug"]
        path = f"/api/courses/{slug}"
        design = client.get(path).json()["design"]
        contract = {**design["contract"], "acceptance": ["使用另一组请求核对统计结果"]}
        payload = {"revision": design["revision"], "contract": contract}
        update = client.patch(path + "/design/contract", json=payload)
        assert update.is_success, update.text
        assert update.json()["invalidated"] == ["cap.2"]
        assert client.patch(path + "/design/contract", json=payload).status_code == 409
        base = course_dir(slug)
        assert course_compiler.verified(base, 1, "cap.1")
        assert not course_compiler.verified(base, 2, "cap.2")
        assert client.get(path).json()["design"]["contract"]["acceptance"] == contract["acceptance"]


def test_project_depth_respects_explicit_budgets_but_not_sample_windows():
    goal = "学 Python 开发离线日志工具箱"
    assert course_planning.project_track(goal + "，每天1小时，统计最近7天")
    assert course_planning.project_track("独立完成一个数据分析应用")
    assert not course_planning.project_track(goal + "，只要6节课")
    assert not course_planning.project_track(goal + "，3小时内完成")
    assert not course_planning.project_track("理解 Python 字符串")


def test_planning_depth_and_constraints():
    from app.course_planning import LearningIntent, requested_count, route_depth
    assert route_depth(LearningIntent(goal="用 Python 做一个离线日志工具箱，每天2节")) == "深入"
    assert route_depth(LearningIntent(goal="开发一个应用，参考第3章")) == "项目"
    assert route_depth(LearningIntent(goal="至少三十节")) == "深入"
    assert course_planning._lesson_budget("每天学2节，最多6节") == (None, 6)
    assert course_planning._lesson_budget("每周3到5节，至少八节") == (8, None)
    assert route_depth(LearningIntent(goal="做一个工具箱，支持命令行、异常处理和测试")) == "深入"
    assert route_depth(LearningIntent(goal="制作网站", depth="精简")) == "精简"
    assert route_depth(LearningIntent(goal="只学六节", depth="深入")) == "按需"
    assert requested_count("用三十二节掌握数据处理") == 32
    assert requested_count("30～60节") == 45
    assert requested_count("每天1小时，统计最近7天，最多12节") is None
    assert requested_count("导入第3章的练习") is None
    assert requested_count("第一课从基础开始") is None
    assert requested_count("总共 1 课") == 1


def test_auto_lesson_count_scales_with_topic_scope_not_bullet_count():
    from app.course_planning import LearningIntent, PlanningStrategy, lesson_scope_units

    goal = (
        "我想系统学习 AI 攻防与信息安全，方向两者兼顾：既学习 AI 自身的安全问题，"
        "也学习如何用 AI 做安全防护与攻防实践；目前学习起点已经明确，我掌握一门编程语言"
        "（如 Python），并了解基本网络和操作系统知识，属于有基础。总课时范围、每日学习时间"
        "与预算我尚未确定，希望由你根据自动判断来安排。"
    )
    contract = course_facts.LearningContract(
        subject="AI 攻防与信息安全（AI 自身安全 + 用 AI 做安全防护与攻防实践）",
        level="有基础",
        known=["掌握一门编程语言（如 Python）", "了解基本网络和操作系统知识"],
        environment="Windows x64 本地隔离环境（本地模型与数据集）",
        deliverable="一条系统化的 AI 攻防与信息安全学习路线与可复现的结业综合项目",
        must_have=[
            "AI 自身安全主线：对抗样本与模型鲁棒性、数据投毒与后门、模型窃取与成员推断等隐私攻击、提示注入与越狱、LLM 应用安全与防护",
            "用 AI 做安全主线：AI 辅助威胁检测与异常识别、AI 辅助漏洞发现与代码审计、AI 辅助日志与告警分析、AI 辅助安全运营与响应",
            "信息安全基础补齐：威胁建模、常见攻击面与防御原则、Web 与网络攻防基础、身份与访问控制、密码学基础应用",
            "攻防实验环境搭建：在 Windows x64 上配置隔离靶场、本地模型与数据集，并给出可复现的安装与验证步骤",
            "每课配套练习与实验任务，含可运行代码或操作步骤与预期结果",
            "阶段验收标准与结业综合项目（同时体现 AI 自身安全与用 AI 做安全两个方向）",
            "学习路线的时间安排建议：总课时、每课课时与阶段划分由课程设计方给出",
        ],
        acceptance=["提交同时覆盖两条主线的结业综合项目与逐阶段验收清单"],
        minutes_per_lesson=45,
    )
    strategy = PlanningStrategy.select(LearningIntent(goal=goal, level="有基础"), contract)
    units = lesson_scope_units(contract.must_have)
    assert strategy.depth == "按需"
    assert units == 22
    # 自动模式下按 must_have 打包的主题数定课时，而不是只按 7 条 must_have 定 7 课。
    assert strategy.lesson_count(len(contract.must_have), units) == 22

    # 用户显式要求课时数时，优先级高于自动容量估算。
    explicit = PlanningStrategy(count=6, low=None, high=None, depth="按需")
    assert explicit.lesson_count(len(contract.must_have), units) == 6


@pytest.mark.parametrize(("role", "sibling"), [("reverse_assess", "reverse_outline"),
                                              ("reverse_outline", "reverse_assess")])
def test_failed_planning_role_keeps_valid_sibling_for_retry(monkeypatch, role, sibling):
    original = course_fixtures.fixture
    calls = []
    failing = True

    def record(kind, data):
        calls.append(kind)
        if kind == role and failing:
            return {}
        return original(kind, data)

    monkeypatch.setattr(course_fixtures, "fixture", record)
    with TestClient(app) as client:
        path = enqueue(client, goal="学习网络原理，共6课")
        failed = wait_for_job(client, "failed")
        assert failed["metrics"]["schema_failures"] == 2
        assert calls.count(role) == 2
        assert calls.count(sibling) == (0 if role == "reverse_assess" else 1)
        assert failed["course"] is None
        base = course_dir(course_jobs.slug_for(failed["id"]))
        assert not base.exists()
        failing = False
        assert client.post(path + "/retry").status_code == 202
        ready = wait_for_job(client, "ready")
        assert ready["metrics"]["resumes"] == 1 and ready["metrics"]["hits"] >= 1
        assert ready["metrics"]["requests"] == len(calls)
        assert calls.count(role) == 3 and calls.count(sibling) == 1
        assert calls.count("contract") == 1


def test_explanation_and_example_start_concurrently(monkeypatch):
    original = course_runtime.Run.call
    groups = ({"explain", "example"},)
    started = set()
    barriers = [asyncio.Event() for _ in groups]

    async def rendezvous(self, provider, role, *args, **kwargs):
        started.add(role)
        for group, barrier in zip(groups, barriers):
            if role in group:
                if group <= started:
                    barrier.set()
                await asyncio.wait_for(barrier.wait(), 2)
        return await original(self, provider, role, *args, **kwargs)

    monkeypatch.setattr(course_runtime.Run, "call", rendezvous)
    with TestClient(app) as client:
        enqueue(client, goal="学习网络原理，共6课", all_lessons=True)
        ready = wait_for_job(client, "ready")
        assert ready["metrics"]["planning_requests"] == 4
        assert all(barrier.is_set() for barrier in barriers)


def test_done_without_manifest_never_marks_ready(monkeypatch):
    async def incomplete(base, slug, node_id, provider, emit, *, regenerate=False):
        await emit({"event": "done"})

    monkeypatch.setattr(course_jobs.course_pipeline, "design", incomplete)
    with TestClient(app) as client:
        enqueue(client)
        failed = wait_for_job(client, "failed")
        assert "没有通过课程质量检查" in failed["error"]
        assert "发布清单" not in failed["error"]
        assert failed["course"] and failed["completed_lessons"] == 0
        for key in ("findings", "plan_quality", "lesson_quality", "last_failure", "calls"):
            assert key not in failed["metrics"]
        assert "发布清单" not in json.dumps(failed.get("checkpoint"), ensure_ascii=False)
        log = client.get(f"/api/course-jobs/{failed['id']}/runtime-log")
        assert log.status_code == 200
        assert log.headers["content-type"].startswith("text/plain")
        assert "未通过发布清单核验" in log.text
        assert "Traceback" in log.text
        monkeypatch.setattr(course_jobs.runtime_log, "read", lambda job_id: None)
        legacy = client.get(f"/api/course-jobs/{failed['id']}/runtime-log")
        assert legacy.status_code == 200
        assert failed["id"] in legacy.text
        assert client.get(f"/api/course-jobs/{uuid4()}/runtime-log").status_code == 404


def test_desktop_submits_regeneration_through_course_jobs():
    with TestClient(app) as client:
        enqueue(client)
        first = wait_for_job(client, "ready")
        target = first["course"]["target"]
        path = f"/api/course-jobs/{uuid4()}"
        result = client.put(path, json={"slug": target["slug"], "node_id": target["id"], "regenerate": True})
        assert result.status_code == 202, result.text
        regenerated = wait_for_job(client, "ready")
        assert regenerated["id"] != first["id"]
        # The optimized lesson path uses one combined semantic review instead
        # of a separate activity review, so a fresh lesson needs four calls.
        assert regenerated["metrics"]["requests"] >= 4
        assert client.get("/api/drafts").status_code == 404
        assert client.get("/api/tickets").status_code == 404
        assert client.post(f"/api/courses/{target['slug']}/nodes/{target['id']}/produce").status_code == 404


def test_full_course_resumes_failed_lesson_switches_model_and_verifies_previous_lessons(monkeypatch):
    monkeypatch.setattr(course_jobs, "job_provider", lambda ref: {"model": ref.model})
    original = course_jobs.course_pipeline.design
    calls = []

    async def prepare(base, slug, node_id, provider, emit, *, regenerate=False):
        calls.append((node_id, provider["model"]))
        if len(calls) == 2:
            raise HTTPException(502, "模型请求失败")
        await original(base, slug, node_id, provider, emit, regenerate=regenerate)

    monkeypatch.setattr(course_jobs.course_pipeline, "design", prepare)
    model = {"provider_id": "fixture", "model": "first", "reasoning_variant": None}
    second_model = dict(model, model="second")
    with TestClient(app) as client:
        path = enqueue(client, all_lessons=True, model=model)
        failed = wait_for_job(client, "failed")
        assert failed["all_lessons"] and failed["completed_lessons"] == 1
        slug = failed["course"]["target"]["slug"]
        nodes = client.get(f"/api/courses/{slug}").json()["graph"]["nodes"]
        assert [node["published"] for node in nodes] == [True, False]
        first, second = [node["id"] for node in nodes]
        assert client.post(path + "/retry", json={"model": second_model}).status_code == 202
        ready = wait_for_job(client, "ready")
        assert ready["completed_lessons"] == 2 and ready["model"] == second_model
        assert ready["course"]["target"]["slug"] == slug
        assert calls == [(first, "first"), (second, "first"), (second, "second")]
        nodes = client.get(f"/api/courses/{slug}").json()["graph"]["nodes"]
        assert all(node["published"] for node in nodes)
        page = course_dir(slug) / course_compiler.paths(1, first)[0]
        page.write_text("损坏的正文", encoding="utf-8")
        assert client.get(path).json()["status"] == "failed"
        assert client.post(path + "/retry").status_code == 202
        assert wait_for_job(client, "ready")["completed_lessons"] == 2
        assert calls[3:] == [(first, "second")]
        assert course_compiler.verified(course_dir(slug), 1, first)


def test_full_course_prepares_every_uncompleted_lesson(monkeypatch):
    original = course_jobs.course_pipeline.design
    calls = []

    async def prepare(base, slug, node_id, provider, emit, *, regenerate=False):
        calls.append(node_id)
        return await original(base, slug, node_id, provider, emit, regenerate=regenerate)

    monkeypatch.setattr(course_jobs.course_pipeline, "design", prepare)
    with TestClient(app) as client:
        enqueue(client, goal="学习网络原理，共2课", all_lessons=True)
        ready = wait_for_job(client, "ready")
        expected = [node["id"] for node in ready["course"]["outline"]]

    assert calls == expected
    assert ready["completed_lessons"] == len(expected)


def test_optimized_lesson_chain_combines_semantic_review(monkeypatch):
    seen = []
    original = course_runtime.Run.call

    async def record(self, provider, role, *args, **kwargs):
        seen.append(role)
        return await original(self, provider, role, *args, **kwargs)

    monkeypatch.setattr(course_runtime.Run, "call", record)
    with TestClient(app) as client:
        enqueue(client, goal="学习网络原理，共2课", all_lessons=True)
        ready = wait_for_job(client, "ready")

    assert ready["metrics"]["requests"] == 12
    assert ready["metrics"]["planning_requests"] == 4
    assert seen.count("review") == 2
    assert seen.count("activities") == 2
    assert seen.count("explain") == 2
    assert seen.count("example") == 2


def test_single_lesson_inherits_model_and_history_reuses_snapshot(monkeypatch):
    model = {"provider_id": "fixture", "model": "learning-model", "reasoning_variant": None}
    with TestClient(app) as client:
        enqueue(client, model=model)
        ready = wait_for_job(client, "ready")
        course = ready["course"]
        slug = course["target"]["slug"]
        second = course["outline"][1]["id"]
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"slug": slug, "node_id": second}).is_success
        lesson = wait_for_job(client, "ready")
        assert lesson["model"] == model and lesson["kind"] == "lesson"
        assert lesson["course"]["target"]["id"] == second
        original = course_jobs.job_snapshot
        calls = []

        def observe(*args, **kwargs):
            calls.append(args[0])
            return original(*args, **kwargs)

        monkeypatch.setattr(course_jobs, "job_snapshot", observe)
        history = client.get(f"/api/course-jobs/history/{slug}").json()
        assert calls == [slug]
        assert [job["id"] for job in history] == [lesson["id"], ready["id"]]
        assert history[-1]["course"]["target"] == course["target"]


def test_system_info_is_available_to_chat_and_saved_for_lesson_generation(monkeypatch, tmp_path):
    from app import course_research, device_context, tools

    monkeypatch.setattr(device_context.platform, "system", lambda: "Windows")
    monkeypatch.setattr(device_context.platform, "machine", lambda: "ARM64")
    result = asyncio.run(tools.execute("get_system_info", {}, ToolContext(read_roots=[tmp_path])))
    expected = {"system": "Windows", "architecture": "arm64"}
    assert json.loads(result["content"]) == expected
    assert "get_system_info" in tools.CHAT_TOOLS
    original = course_fixtures.fixture
    prompts = []

    def capture(role, data):
        if role == "contract":
            prompts.append(data["device"])
        return original(role, data)

    monkeypatch.setattr(course_fixtures, "fixture", capture)
    with TestClient(app) as client:
        enqueue(client)
        slug = wait_for_job(client, "ready")["course"]["target"]["slug"]
        research = client.get(f"/api/courses/{slug}").json()["research"]
        assert research["device"] == expected
        assert "Windows" in prompts[0] and "远程环境优先" in prompts[0]
        saved = course_research.CourseResearch.model_validate(research)
        assert '"architecture": "arm64"' in saved.prompt_text(include_sources=False)


def test_project_course_and_assisted_answers_inform_next_lesson():
    with TestClient(app) as client:
        enqueue(client, "开发一个离线日志应用")
        course = wait_for_job(client, "ready")["course"]
        assert len(course["outline"]) == 12
        slug = course["target"]["slug"]
        url = f"/api/courses/{slug}/nodes/{course['target']['id']}"
        page = client.get(url + "/reading").json()
        for i, value in enumerate(["0", "2"]):
            result = client.put(url + "/inline-submission", json={
                "version": page["practice_version"], "expected_revision": 0, "operation": str(uuid4()),
                "question": page["exercises"][i]["id"], "assisted": bool(i), "value": value})
            assert result.json()["feedback"]["correct"]
            assert result.json()["signal"]["mode"] == "apply"
        assert result.json()["signal"]["independent"] == 1
        second = course["outline"][1]["id"]
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"slug": slug, "node_id": second}).is_success
        signal = wait_for_job(client, "ready")["metrics"]["signal"]
        assert signal["independent"] == 1 and signal["mode"] == "apply"
        assert "answer" not in signal


def test_guided_course_requires_checkpoint_evidence_through_final_lesson():
    from app.learning_contract import CHECKPOINT_ANCHOR

    def complete(client, slug, node):
        path = f"/api/courses/{slug}/nodes/{node}"
        assert client.post(path + "/start-learning").is_success
        assert client.put(path + "/progress", json={"status": "已学完"}).status_code == 409
        state = client.get(path + "/practice-state").json()
        item = next(item for item in state["items"] if item.get("checkpoint"))
        assert item["anchor"] == CHECKPOINT_ANCHOR
        assert "answer" not in item and "criteria" not in item
        operation = str(uuid4())
        attempt = client.put(path + "/practice-submission", json={
            "operation": operation, "version": state["version"], "question": item["id"],
            "value": "共一条 GET，方法列中仅第二行符合。",
            "expected_revision": state["drafts"][item["id"]]["revision"],
        })
        assert attempt.is_success
        reference = attempt.json()["result"]["reference"]
        assert reference["answer"]
        evidence = {"status": "已学完", "checkpoint_operation": operation, "checkpoint_criteria": [0]}
        assert client.put(path + "/progress", json=evidence).status_code == 422
        evidence["checkpoint_criteria"] = list(range(len(reference["criteria"].splitlines())))
        assert client.put(path + "/progress", json=evidence).json()["node"]["status"] == "已学完"

    with TestClient(app) as client:
        enqueue(client)
        ready = wait_for_job(client, "ready")
        slug = ready["course"]["target"]["slug"]
        complete(client, slug, ready["course"]["target"]["id"])
        course = client.get(f"/api/courses/{slug}").json()
        final = course["recommendation"]["target"]["id"]
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"slug": slug, "node_id": final}).status_code == 202
        wait_for_job(client, "ready")
        assert client.get(f"/api/courses/{slug}/nodes/{final}/practice-state").json()["checkpoint"]["lab_task"]
        complete(client, slug, final)
        course = client.get(f"/api/courses/{slug}").json()
        assert course["recommendation"]["action"] == "review"
        assert all(node["status"] == "已学完" for node in course["graph"]["nodes"])


def test_output_submission_preserves_spaces_and_handles_windows_line_endings(monkeypatch):
    item = {"kind": "开放题", "id": "输出#0", "anchor": "输出", "q": "打印两行",
            "expected_output": " A\nB", "sample_code": "print(' A\\nB')", "why": "首行有空格"}
    monkeypatch.setattr(learning_activity, "question_for", lambda *args: item)
    public = learning_activity._public_question(item)
    assert public["kind"] == "运行结果" and "expected_output" not in public
    with TestClient(app) as client:
        url = f"/api/courses/test-{uuid4().hex}/nodes/intro/practice-submission"
        for rev, answer in enumerate(("A\nB", " A\r\nB\r\n")):
            payload = {"question": item["id"], "version": "a"*64, "operation": str(uuid4()),
                       "expected_revision": rev, "value": answer}
            result = client.put(url, json=payload).json()["result"]
            assert result["answer"] == answer
            assert result["feedback"]["correct"] == bool(rev)
            assert client.put(url, json=payload).json()["result"] == result


def test_single_choice_label_works_in_both_practice_views(monkeypatch):
    item = {"kind": "单选题", "id": "判断#0", "anchor": "判断", "q": "哪项为真？",
            "opts": ["甲", "乙"], "ans": 1, "tier": "快速自测"}
    version = "a" * 64
    monkeypatch.setattr(learning_activity, "bank", lambda *args: (version, {item["id"]: item}))
    public = learning_activity._public_question(item)
    assert public["kind"] == "客观题" and public["opts"] == item["opts"] and "ans" not in public
    with TestClient(app) as client:
        url = f"/api/courses/test-{uuid4().hex}/nodes/intro/"
        payload = {"question": item["id"], "version": version, "expected_revision": 0, "value": "1"}
        inline = client.put(url + "inline-submission", json={**payload, "operation": str(uuid4())}).json()
        assert inline["feedback"]["correct"] and inline["signal"]["independent"] == 1
        card = client.put(url + "practice-submission", json={**payload, "operation": str(uuid4())}).json()
        assert card["result"]["feedback"]["correct"]


def test_restart_resumes_running_job_and_finalizes_cancellation():
    course_jobs.initialize()
    with course_jobs.database() as db:
        db.executemany(
            "INSERT INTO course_jobs(uid,id,goal,level,created,status,stage) VALUES (?,?,?,'自动判断',0,?,'测试')",
            [("a", str(uuid4()), "学习", "running"), ("b", str(uuid4()), "继续学", "queued"),
             ("c", str(uuid4()), "停止学", "cancelling")],
        )
    course_jobs.initialize()
    with course_jobs.database() as db:
        assert course_jobs.latest(db, "a")["status"] == "queued"
        assert course_jobs.latest(db, "c")["status"] == "cancelled"
        assert course_jobs.latest(db, "b")["status"] == "queued"
    assert {course_jobs.claim()["uid"], course_jobs.claim()["uid"]} == {"a", "b"}
    assert course_jobs.claim() is None


def test_numeric_example_tool():
    async def check(**args):
        return await _tool_check_numeric_example(args, ToolContext())

    assert json.loads(asyncio.run(check(operation="subtract", left="80", right="60", expected="25"))["content"]) == {
        "computed": "20", "matches": False,
    }
    assert json.loads(asyncio.run(check(
        operation="divide", left="2", right="3", expected="0.67", decimal_places=2
    ))["content"])["matches"]
    assert asyncio.run(check(operation="divide", left="2", right="0", expected="1"))["is_error"]


def test_queued_job_can_be_cancelled_and_conflicting_target_is_rejected(monkeypatch):
    monkeypatch.setattr(course_jobs, "claim", lambda: None)
    with TestClient(app) as client:
        key = str(uuid4())
        path = f"/api/course-jobs/{key}"
        payload = {"goal": "理解指针"}
        assert client.put(path, json=payload).status_code == 202
        assert client.put(f"/api/course-jobs/{uuid4()}", json=payload).json()["id"] == key
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"goal": "理解递归"}).status_code == 409
        assert client.post(path + "/cancel").json()["status"] == "cancelled"
        assert client.get(path).json()["status"] == "cancelled"
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"goal": "理解递归"}).status_code == 202


def test_home_overview_reads_positions_and_each_progress_once(monkeypatch, tmp_path):
    from app import curriculum_store as store, learning_overview

    for number in range(10):
        (tmp_path / f"course-{number}").mkdir()
    monkeypatch.setattr(store, "subjects_dir", lambda: tmp_path)
    monkeypatch.setattr(store, "subject_dir", lambda slug: tmp_path / slug)
    monkeypatch.setattr(store, "get_subject", lambda slug: {"slug": slug, "name": slug})
    monkeypatch.setattr(store, "get_curriculum", lambda _: {
        "nodes": [{"id": "lesson", "status": "未开始", "title": "Lesson", "kind": "概念"}],
    })
    counts = {}

    def progress(slug):
        counts[slug] = counts.get(slug, 0) + 1
        return {"nodes": {}}

    positions_reads = []

    def positions():
        positions_reads.append(True)
        return {}

    monkeypatch.setattr(store, "get_progress", progress)
    monkeypatch.setattr(learning_activity, "positions", positions)
    monkeypatch.setattr(learning_activity, "pending_practice", lambda _, **kwargs: {})
    monkeypatch.setattr(learning_activity, "due_reviews", lambda _, **kwargs: [])
    result = learning_overview.overview()
    assert result["lesson"]["id"] == "lesson"
    assert positions_reads == [True]
    assert counts == {f"course-{i}": 1 for i in range(10)}


def test_running_course_job_releases_worker_on_cancel(monkeypatch):
    entered = threading.Event()
    interrupted = threading.Event()

    async def plan(intent, **_options):
        entered.set()
        try:
            await asyncio.Event().wait()
        finally:
            interrupted.set()

    monkeypatch.setattr(course_jobs, "plan_learning_course", plan)
    with TestClient(app) as client:
        path = enqueue(client)
        assert entered.wait(3)
        assert client.post(path + "/cancel").is_success
        assert interrupted.wait(3)
        assert wait_for_job(client, "cancelled", timeout=3)["id"] == path.rsplit("/", 1)[1]


def test_course_user_error_hides_runtime_details_and_keeps_actionable_errors():
    code, message = errors.course_user_error(
        HTTPException(502, "反推引擎校验未通过（outline_review）：独立大纲审校仍有 3 个阻断问题 [assessment]/[load]")
    )
    assert code == errors.COURSE_CODE_QUALITY
    assert "反推引擎" not in message and "outline_review" not in message and "阻断" not in message
    assert "运行日志" in message and "开发者" in message

    code, message = errors.course_user_error(
        HTTPException(502, "第 1/2 节 · 网络基础 课件未通过发布清单核验，请重新准备。")
    )
    assert code == errors.COURSE_CODE_QUALITY
    assert "发布清单" not in message

    code, message = errors.course_user_error(HTTPException(404, "找不到课程。"))
    assert (code, message) == (errors.COURSE_CODE_REQUEST, "找不到课程。")
    code, message = errors.course_user_error(HTTPException(422, "未找到可用的课程大纲。"))
    assert (code, message) == (errors.COURSE_CODE_REQUEST, "未找到可用的课程大纲。")

    code, message = errors.course_user_error(RuntimeError("budget 预算已用尽"))
    assert code == errors.COURSE_CODE_BUDGET and "时间、请求或费用上限" in message
    code, message = errors.course_user_error(ValueError("unexpected internal state"))
    assert code == errors.COURSE_CODE_INTERNAL and "内部问题" in message and "unexpected" not in message

    sanitized = errors.sanitize_course_job_error("[internal] 反推引擎校验未通过：outline_review 阻断 3 项")
    assert "反推引擎" not in sanitized and "outline_review" not in sanitized


def test_runtime_log_redacts_secrets_and_validates_job_id(monkeypatch, tmp_path):
    monkeypatch.setattr(runtime_log, "directory", lambda: tmp_path / "runtime-logs" / "course-jobs")
    job_id = str(uuid4())
    runtime_log.append(
        job_id, "model_request",
        headers={"Authorization": "Bearer sk-secretvalue123456", "x-api-key": "plain-secret"},
        note="api_key=sk-anothersecret123456",
    )
    try:
        raise RuntimeError("boom sk-abcdef123456")
    except RuntimeError as exc:
        runtime_log.log_exception(job_id, "job_failed", exc)
    text = runtime_log.read(job_id)
    assert text is not None
    assert "sk-secretvalue123456" not in text
    assert "sk-anothersecret123456" not in text
    assert "sk-abcdef123456" not in text
    assert "boom" in text and "Traceback" in text
    assert len(text.splitlines()) == 2
    with pytest.raises(ValueError):
        runtime_log.log_path("../escape")
