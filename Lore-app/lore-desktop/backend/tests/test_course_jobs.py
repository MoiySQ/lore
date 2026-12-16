from __future__ import annotations

import secrets
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from app import course_jobs, learning_activity
from app.desktop_app import app
from app.tools import ToolContext, _tool_check_numeric_example


def register(client):
    assert client.get("/api/runtime").is_success
    return {}


def wait_for_job(client, status):
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        job = client.get("/api/course-jobs").json()
        if job and job["status"] == status:
            return job
        time.sleep(0.05)
    raise AssertionError(f"Expected {status}, last job was {job}")


def legacy_retry_first_lesson_keeps_outline_and_account_isolation(monkeypatch):
    monkeypatch.delenv("STUDYMATE_ORIGIN", raising=False)
    real_produce = course_jobs.produce.run_produce
    attempts = []

    async def fail_once(base, slug, node_id, provider, emit):
        attempts.append(slug)
        if len(attempts) == 1:
            await emit({"event": "error", "message": "Simulated upstream failure"})
            return
        await real_produce(base, slug, node_id, provider, emit)

    monkeypatch.setattr(course_jobs.produce, "run_produce", fail_once)
    with TestClient(app) as web:
        credentials = register(web)
        desktop, stranger = TestClient(app), TestClient(app)
        assert desktop.post("/api/account/login", json=credentials).is_success
        register(stranger)
        key = str(uuid4())
        url = "/api/course-jobs/" + key
        intent = {"goal": "学会解释网络是如何通信的"}
        assert web.put(url, json=intent).status_code == 202
        assert desktop.put(url, json=intent).json()["id"] == key
        assert stranger.get("/api/course-jobs").json() is None
        assert stranger.post(url + "/retry").status_code == 404
        failed = wait_for_job(desktop, "failed")
        slug = failed["course"]["target"]["slug"]
        assert desktop.post(url + "/retry").status_code == 202
        assert desktop.post(url + "/retry").status_code == 202
        ready = wait_for_job(web, "ready")
        assert ready["course"]["target"]["slug"] == slug
        assert attempts == [slug, slug]
        assert len(desktop.get("/api/courses").json()) == 1


def test_failed_plan_preserves_upstream_reason_without_exposing_response(monkeypatch):
    from app import course_planning
    from app.llm import ProviderError

    async def reject(*args, **kwargs):
        raise ProviderError("Private upstream response", status=429)

    monkeypatch.setattr(course_planning.roles, "dispatch_role", reject)
    with TestClient(app) as client:
        url = "/api/course-jobs/" + str(uuid4())
        assert client.put(url, json={"goal": "理解整数除法"}).status_code == 202
        assert wait_for_job(client, "failed")["error"] == "模型接口暂时限流。请稍后重试。"


def test_empty_outline_retries_once_with_compact_prompt(monkeypatch):
    from app import course_planning
    from app.llm import EmptyModelResponse

    actual_dispatch = course_planning.roles.dispatch_role
    attempts = []

    async def dispatch(provider, route, values, **kwargs):
        attempts.append((values, kwargs["course_budget"]))
        if len(attempts) == 1:
            raise EmptyModelResponse("No text")
        return await actual_dispatch(provider, route, values, **kwargs)

    monkeypatch.setattr(course_planning.roles, "dispatch_role", dispatch)
    with TestClient(app) as client:
        url = "/api/course-jobs/" + str(uuid4())
        assert client.put(url, json={"goal": "理解整数除法", "web_search": False}).is_success
        wait_for_job(client, "ready")
    assert len(attempts) == 2 and all(use_budget for _, use_budget in attempts)
    assert len(attempts[1][0]) < len(attempts[0][0])
    assert "理解整数除法" in attempts[1][0]


def test_python_beginner_course_publishes_installation_as_first_lesson():
    from app.course_planning import LearningIntent, learner_entry

    assert learner_entry(LearningIntent(goal="使用 Python 整理文件", level="零基础"))[1]
    assert not learner_entry(LearningIntent(goal="使用 Python 整理文件", level="有基础"))[1]
    assert not learner_entry(LearningIntent(goal="已安装 Python，想学习编程", level="零基础"))[1]
    assert learner_entry(LearningIntent(goal="我已经会 Python 基本语法，想学文件处理"))[1:] == (False, True)
    assert learner_entry(LearningIntent(goal="我想从安装 Python 开始学习", level="有基础"))[1:] == (True, False)
    with TestClient(app) as client:
        path = "/api/course-jobs/" + str(uuid4())
        assert client.put(path, json={"goal": "用 Python 整理文件", "level": "零基础", "web_search": False}).is_success
        ready = wait_for_job(client, "ready")
        assert ready["level"] == "零基础" and ready["milestone"] == 4
        assert ready["course"]["outline"][0]["title"] == "安装 Python 并运行首个脚本"
        slug = ready["course"]["target"]["slug"]
        assert any(course["slug"] == slug for course in client.get("/api/courses").json())
        lesson = client.get(f"/api/courses/{slug}/lessons").json()["lessons"][0]
        assert "python --version" in client.get(f"/api/courses/{slug}/files/{lesson['file']}").text
        reading = client.get(f"/api/courses/{slug}/nodes/{lesson['node_id']}/reading")
        assert reading.is_success
        assert "python --version" in reading.json()["markdown"]
        assert reading.json()["exercises"]
        assert all(item["anchor"] != lesson["checkpoint_anchor"] for item in reading.json()["exercises"])


def test_system_info_is_available_to_chat_and_saved_for_lesson_generation(monkeypatch, tmp_path):
    import asyncio
    import json

    from app import course_planning, course_research, device_context, tools

    monkeypatch.setattr(device_context.platform, "system", lambda: "Windows")
    monkeypatch.setattr(device_context.platform, "machine", lambda: "ARM64")
    result = asyncio.run(tools.execute("get_system_info", {}, ToolContext(read_roots=[tmp_path])))
    expected = {"system": "Windows", "architecture": "arm64"}
    assert json.loads(result["content"]) == expected
    assert "get_system_info" in tools.CHAT_TOOLS

    dispatch = course_planning.roles.dispatch_role
    prompts = []

    async def capture(provider, route, values, **kwargs):
        if route == "generate":
            prompts.append(values)
        return await dispatch(provider, route, values, **kwargs)

    monkeypatch.setattr(course_planning.roles, "dispatch_role", capture)
    with TestClient(app) as client:
        url = "/api/course-jobs/" + str(uuid4())
        assert client.put(url, json={"goal": "学习网络基础", "web_search": False}).is_success
        ready = wait_for_job(client, "ready")
        slug = ready["course"]["target"]["slug"]
        research = client.get(f"/api/courses/{slug}").json()["research"]
        assert research["device"] == expected
        assert '"system": "Windows"' in prompts[0] and "远程环境优先" in prompts[0]
        saved = course_research.CourseResearch.model_validate(research)
        assert '"architecture": "arm64"' in saved.prompt_text(include_sources=False)


def test_course_for_learner_with_experience_starts_with_a_diagnostic_and_application():
    with TestClient(app) as client:
        path = "/api/course-jobs/" + str(uuid4())
        assert client.put(path, json={"goal": "用开发者工具排查网络请求", "level": "有基础",
                                      "web_search": False}).is_success
        ready = wait_for_job(client, "ready")
        assert ready["level"] == "有基础"
        assert ready["course"]["outline"][0]["title"] == "用网络面板定位请求"
        slug = ready["course"]["target"]["slug"]
        lesson = client.get(f"/api/courses/{slug}/lessons").json()["lessons"][0]
        assert "## 起点自测" in client.get(f"/api/courses/{slug}/files/{lesson['file']}").text


def test_incomplete_practical_delivery_retries_with_missing_paths(monkeypatch):
    import asyncio

    from app import llm, produce

    calls = []
    required = produce.required_artifacts("produce_quiz", 1, "demo.intro", "实操")

    async def complete_delivery(_provider, _route, values, **_kwargs):
        calls.append(values)
        paths = required if len(calls) > 1 else required[:1]
        return {"files": [{"path": path, "content": "示例"} for path in paths]}

    async def emit(_event):
        pass

    monkeypatch.setattr(llm, "is_fixture_mode", lambda: False)
    monkeypatch.setattr(llm, "supports_tools", lambda _provider: False)
    monkeypatch.setattr(produce.roles, "dispatch_role", complete_delivery)
    result = asyncio.run(produce.dispatch(
        {}, "produce_quiz", "按要求出题", lambda _: {}, emit,
        index=1, node_id="demo.intro", kind="实操",
    ))
    assert len(calls) == 2
    assert "缺少必需的非空文件" in calls[1]
    assert required[1] in calls[1]
    assert {item["path"] for item in result["files"]} == set(required)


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
            "value": "我先比较客户端与服务端的记录，再根据是否收到请求决定排查顺序。",
            "expected_revision": state["drafts"][item["id"]]["revision"],
        })
        assert attempt.is_success
        assert attempt.json()["result"]["reference"]["answer"]
        evidence = {"status": "已学完", "checkpoint_operation": operation, "checkpoint_criteria": [0]}
        assert client.put(path + "/progress", json=evidence).status_code == 422
        evidence["checkpoint_criteria"].append(1)
        assert client.put(path + "/progress", json=evidence).json()["node"]["status"] == "已学完"

    with TestClient(app) as client:
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"goal": "定位网络故障"}).status_code == 202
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


def test_full_course_resumes_the_failed_lesson_with_the_new_model(monkeypatch):
    monkeypatch.setattr(course_jobs, "is_fixture_mode", lambda: False)
    monkeypatch.setattr(course_jobs.config, "get_session_provider", lambda active: {
        "model": active["model"], "api_key": "fixture-key",
    })
    real_plan = course_jobs.plan_learning_course
    real_produce = course_jobs.produce.run_produce
    outline_models = []
    lesson_models = []

    async def plan(intent, **options):
        outline_models.append(options["provider"]["model"])
        return await real_plan(intent, **options)

    async def prepare(base, slug, node_id, provider, emit, **options):
        lesson_models.append((node_id, provider["model"]))
        if len(lesson_models) == 2:
            await emit({"event": "error", "code": "role_empty"})
            return
        await real_produce(base, slug, node_id, provider, emit, **options)

    monkeypatch.setattr(course_jobs, "plan_learning_course", plan)
    monkeypatch.setattr(course_jobs.produce, "run_produce", prepare)
    path = f"/api/course-jobs/{uuid4()}"
    first_model = {"provider_id": "fixture", "model": "first"}
    second_model = {"provider_id": "fixture", "model": "second"}
    intent = {"goal": "解释网络通信过程", "web_search": False, "all_lessons": True, "model": first_model}
    with TestClient(app) as client:
        assert client.put(path, json=intent).status_code == 202
        failed = wait_for_job(client, "failed")
        assert failed["all_lessons"] and failed["completed_lessons"] == 1
        slug = failed["course"]["target"]["slug"]
        nodes = client.get(f"/api/courses/{slug}").json()["graph"]["nodes"]
        assert [node["published"] for node in nodes] == [True, False]
        assert client.post(path + "/retry", json={"model": second_model}).status_code == 202
        ready = wait_for_job(client, "ready")
        assert ready["completed_lessons"] == 2
        assert ready["model"]["model"] == "second"
        assert ready["course"]["target"]["slug"] == slug
        assert client.put(path, json=intent).json()["id"] == ready["id"]
        nodes = client.get(f"/api/courses/{slug}").json()["graph"]["nodes"]
        assert [node["published"] for node in nodes] == [True, True]
        assert outline_models == ["first"]
        assert lesson_models == [(nodes[0]["id"], "first"), (nodes[1]["id"], "first"), (nodes[1]["id"], "second")]


def test_restart_resumes_running_job_and_finalizes_cancellation(monkeypatch, tmp_path):
    monkeypatch.setattr(course_jobs.config, "DATA_DIR", tmp_path)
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
    import asyncio
    import json

    async def check(**args):
        return await _tool_check_numeric_example(args, ToolContext())

    assert json.loads(asyncio.run(check(operation="subtract", left="80", right="60", expected="25"))["content"]) == {
        "computed": "20", "matches": False,
    }
    assert json.loads(asyncio.run(check(
        operation="divide", left="2", right="3", expected="0.67", decimal_places=2
    ))["content"])["matches"]
    assert asyncio.run(check(operation="divide", left="2", right="0", expected="1"))["is_error"]

def legacy_account_clients_handoff_lesson_and_practice(monkeypatch):
    with TestClient(app) as service:
        browser = TestClient(app)
        credentials = register(browser)
        desktop = TestClient(app)
        assert desktop.post("/api/account/login", json=credentials).is_success

        def enqueue(client, payload):
            response = client.put(f"/api/course-jobs/{uuid4()}", json=payload)
            assert response.status_code == 202, response.text
            return response.json()["id"]

        first_job = enqueue(browser, {"goal": "学会解释网络是如何通信的"})
        browser.close()
        ready = wait_for_job(desktop, "ready")
        assert ready["id"] == first_job
        slug = ready["course"]["target"]["slug"]
        nodes = desktop.get(f"/api/courses/{slug}").json()["graph"]["nodes"]
        first, second = (node["id"] for node in nodes[:2])
        assert desktop.get(f"/api/courses/{slug}/lessons").json()["lessons"][0]["availability"]["state"] == "ready"

        browser = TestClient(app)
        assert browser.post("/api/account/login", json=credentials).is_success
        next_job = enqueue(browser, {"slug": slug, "node_id": second})
        browser.close()
        ready = wait_for_job(desktop, "ready")
        assert ready["id"] == next_job
        assert ready["course"]["target"]["id"] == second
        assert len(desktop.get(f"/api/course-jobs/history/{slug}").json()) == 2

        assert desktop.post(f"/api/courses/{slug}/nodes/{second}/start-learning").is_success
        assert desktop.put(f"/api/courses/{slug}/nodes/{second}/reading-position").is_success
        assert desktop.get("/api/home/today").json()["lesson"]["id"] == second
        assert desktop.get(f"/api/courses/{slug}").json()["recommendation"]["target"]["id"] == second
        assert desktop.put(f"/api/courses/{slug}/nodes/{second}/progress", json={"status": "已学完"}).is_success

        browser = TestClient(app)
        assert browser.post("/api/account/login", json=credentials).is_success
        path = f"/api/courses/{slug}/nodes/{first}"
        state = browser.get(path + "/practice-state").json()
        choice = next(item for item in state["items"] if item.get("opts"))
        assert "ans" not in choice and "why" not in choice
        fields = {"question": choice["id"], "version": state["version"], "expected_revision": 0, "value": "0"}
        draft = browser.put(path + "/practice-draft", json=fields).json()
        assert draft == {"conflict": False, "revision": 1, "value": "0"}
        resume = {"question": choice["id"], "version": state["version"]}
        today = desktop.get("/api/home/today").json()["recommendation"]
        assert today["target"]["id"] == first
        assert today["practice"] == resume
        assert desktop.get(f"/api/courses/{slug}").json()["recommendation"] == today
        assert "practice" not in desktop.get(f"/api/courses/{slug}", params={"current": second}).json()["recommendation"]
        with monkeypatch.context() as edited:
            bank = learning_activity.bank

            def updated_bank(course, node):
                version, items = bank(course, node)
                return ("f" * 64 if (course, node) == (slug, first) else version), items

            edited.setattr(learning_activity, "bank", updated_bank)
            assert "practice" not in desktop.get("/api/home/today").json()["recommendation"]
            history = desktop.get(path + "/practice-state").json()["history"]
            assert {"kind": "draft", "question": choice["id"], "value": "0"} in history
        conflict = desktop.put(path + "/practice-draft", json={**fields, "value": "1"}).json()
        assert conflict == {"conflict": True, "revision": 1, "value": "0"}
        answer = {**fields, "expected_revision": 1, "operation": str(uuid4())}
        submitted = desktop.put(path + "/practice-submission", json=answer).json()
        assert isinstance(submitted["result"]["feedback"]["correct"], bool)
        assert desktop.put(path + "/practice-submission", json=answer).json() == submitted
        assert browser.get(path + "/practice-state").json()["results"][choice["id"]] == submitted["result"]
        assert "practice" not in browser.get("/api/home/today").json()["recommendation"]

        stranger = TestClient(app)
        register(stranger)
        assert stranger.get(path + "/practice-state").status_code == 404


def test_recommendation_skips_completed_lessons_and_returns_to_earlier_gap(new_subject, cs):
    slug, base = new_subject
    nodes = [{"id": name, "title": name, "kind": "概念", "prerequisites": [], "objective": name}
             for name in ("first", "second", "third")]
    cs.save_curriculum(slug, {"nodes": nodes, "edges": []})
    cs.save_progress(slug, {"nodes": {"second": {"status": "学习中"}, "third": {"status": "已学完"}}})
    from app.learning_overview import recommend
    assert recommend(slug)["target"]["id"] == "second"
    follow = recommend(slug, "second")
    assert follow["target"]["id"] == "first"
    assert follow["action"] == "catch_up"
    from app.produce import lesson_availability, lesson_rel
    content = base / lesson_rel(1, "first", "md")
    content.parent.mkdir(exist_ok=True)
    content.write_text("Lesson", encoding="utf-8")
    assert lesson_availability(base, 1, "first", "概念") == {
        "state": "missing", "missing": [lesson_rel(1, "first", "quiz.json")]
    }

def test_queued_job_can_be_cancelled_and_conflicting_target_is_rejected(monkeypatch):
    monkeypatch.setattr(course_jobs, "claim", lambda: None)
    with TestClient(app) as client:
        register(client)
        key = str(uuid4())
        path = f"/api/course-jobs/{key}"
        payload = {"goal": "理解指针"}
        assert client.put(path, json=payload).status_code == 202
        assert client.put(f"/api/course-jobs/{uuid4()}", json=payload).json()["id"] == key
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"goal": "理解递归"}).status_code == 409
        assert client.post(path + "/cancel").json()["status"] == "cancelled"
        assert client.get(path).json()["status"] == "cancelled"
        assert client.put(f"/api/course-jobs/{uuid4()}", json={"goal": "理解递归"}).status_code == 202


def test_retry_reuses_completed_content_stage(monkeypatch, tmp_path):
    monkeypatch.setattr(course_jobs, "database_path", lambda: tmp_path / "isolated-jobs.sqlite3")
    routes = []
    dispatch = course_jobs.produce.dispatch
    fail_quiz = True

    async def fail_first_quiz(provider, route, *args, **kwargs):
        nonlocal fail_quiz
        routes.append(route)
        if route == "produce_quiz" and fail_quiz:
            fail_quiz = False
            return None
        return await dispatch(provider, route, *args, **kwargs)

    monkeypatch.setattr(course_jobs.produce, "dispatch", fail_first_quiz)
    job_id = str(uuid4())
    url = f"/api/course-jobs/{job_id}"
    with TestClient(app) as client:
        assert client.put(url, json={"goal": "学会拆解网络通信过程"}).status_code == 202
        failed = wait_for_job(client, "failed")
        assert failed["id"] == job_id
        slug = failed["course"]["target"]["slug"]
        assert all(course["slug"] != slug for course in client.get("/api/courses").json())
        assert client.get(f"/api/courses/{slug}/lessons").json() == {"lessons": []}
        assert not client.get(f"/api/courses/{slug}").json()["graph"]["nodes"][0]["published"]
        assert client.post(url + "/retry").status_code == 202
        ready = wait_for_job(client, "ready")
        assert ready["id"] == job_id
        assert client.get(f"/api/courses/{slug}").json()["graph"]["nodes"][0]["published"]
        assert routes.count("produce_content") == 1
        assert routes.count("produce_quiz") == 2


def test_history_reuses_course_snapshot_and_keeps_first_lesson(monkeypatch, tmp_path):
    from app import config
    from app.scope import account_id

    monkeypatch.setattr(config, "DATA_DIR", tmp_path)
    course_jobs.initialize()
    job_id = uuid4()
    slug = course_jobs.slug_for(str(job_id))
    calls = []
    for name, value in [
        ("get_subject", {"name": "Fixture"}),
        ("get_curriculum", {"nodes": [{"id": "lesson", "title": "Lesson"}]}),
        ("get_progress", {"nodes": {}}),
    ]:
        def record(target, name=name, value=value):
            calls.append((name, target))
            return value
        monkeypatch.setattr(course_jobs.cs, name, record)
    token = account_id.set("local")
    try:
        with course_jobs.database() as db:
            for index in range(15):
                original = index == 0
                db.execute(
                    """INSERT INTO course_jobs(uid,id,goal,level,slug,node_id,created,status,stage)
                    VALUES ('local',?,'fixture','',?,?,?,'ready','done')""",
                    (str(job_id if original else uuid4()), None if original else slug,
                     None if original else "lesson", index),
                )
        jobs = course_jobs.history(slug)
        assert len(jobs) == 15
        assert jobs[-1]["id"] == str(job_id)
        assert calls == [(name, slug) for name in ("get_subject", "get_curriculum", "get_progress")]
    finally:
        account_id.reset(token)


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


def test_running_course_job_releases_worker_on_cancel(monkeypatch, tmp_path):
    import asyncio
    import threading
    from types import SimpleNamespace

    monkeypatch.setattr(course_jobs, "config", SimpleNamespace(DATA_DIR=tmp_path))
    monkeypatch.setattr(course_jobs, "require_provider", lambda: {})
    entered = threading.Event()
    interrupted = threading.Event()

    async def plan(intent, **_options):
        entered.set()
        try:
            await asyncio.sleep(60)
        finally:
            interrupted.set()

    monkeypatch.setattr(course_jobs, "plan_learning_course", plan)
    with TestClient(app) as client:
        path = "/api/course-jobs/" + str(uuid4())
        assert client.put(path, json={"goal": "取消正在等待模型的任务", "web_search": False}).status_code == 202
        assert entered.wait(3)
        assert client.post(path + "/cancel").is_success
        assert interrupted.wait(3)
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline and client.get(path).json()["status"] != "cancelled":
            time.sleep(0.02)
        assert client.get(path).json()["status"] == "cancelled"
