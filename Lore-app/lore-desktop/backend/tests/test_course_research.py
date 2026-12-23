from __future__ import annotations

import asyncio
import json
import time
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, course_research
from app.desktop_app import app as desktop_app
from app.lesson_visuals import render_flows


@pytest.fixture(autouse=True)
def _isolated_cache(monkeypatch):
    from app import course_runtime

    monkeypatch.setattr(course_runtime, "cache", lambda *_args, **_kwargs: None)


def _rss(*items: tuple[str, str, str]) -> str:
    entries = "".join(
        f"<item><title>{title}</title><link>{url}</link><description>{desc}</description></item>"
        for title, url, desc in items
    )
    return f"<rss><channel>{entries}</channel></rss>"


def test_research_queries_are_topic_scoped_and_bounded():
    queries = course_research._queries("我零基础，用 Windows 学 Python 做日志统计，导出 CSV")
    assert len(queries) == 3
    assert all("Windows" in query and "Python" in query for query in queries)
    assert all("我零基础" not in query for query in queries)
    assert "官方文档" in queries[0]
    ai = course_research._queries("系统学习 AI 攻防与信息安全，方向两者兼顾，最终能独立完成综合项目")
    assert len(ai) == 3 and all("AI" in query and "攻防" in query for query in ai)


def test_relevance_requires_core_topic_coverage_not_one_platform_word():
    goal = "我零基础，用 Windows 学 Python 做日志统计，导出 CSV"
    irrelevant = course_research.Source(title="Windows CSV 工具", url="https://example.org/")
    assert not course_research._relevant(goal, irrelevant)
    relevant = course_research.Source(
        title="Python 日志统计与 CSV 导出教程", url="https://example.org/python-csv",
        snippet="在 Windows 上运行 Python 脚本，统计日志并导出 CSV")
    assert course_research._relevant(goal, relevant)
    portal = course_research.Source(
        title="Bing 搜索结果", url="https://www.bing.com/search?q=python",
        snippet="Python 日志统计 CSV")
    assert not course_research._relevant(goal, portal)
    assert course_research._relevant(
        "我想学习线性代数", course_research.Source(title="线性代数教程", url="https://example.org/math"))
    assert not course_research._relevant(
        "我想学习线性代数", course_research.Source(title="Windows CSV 工具", url="https://example.org/"))
    assert not course_research._relevant(
        "零基础学 Python", course_research.Source(
            title="C++ reference - cppreference.com", url="https://en.cppreference.com/w/"))


def test_search_bounds_deduplicates_and_continues_on_failed_engine_request(monkeypatch):
    monkeypatch.delenv("LORE_SEARXNG_SEARCH_URL", raising=False)
    monkeypatch.setattr(course_research, "is_fixture_mode", lambda: False)
    requests = []

    def serve(request):
        requests.append(request)
        if request.url.host == "docs.python.org":
            return httpx.Response(
                200,
                text="<html><nav>menu</nav><main><p>Python installation documentation.</p></main></html>",
                headers={"content-type": "text/html"},
            )
        if "official" not in request.url.params["q"]:
            return httpx.Response(503)
        return httpx.Response(200, text=_rss(
            ("Python docs", "https://docs.python.org/3/#install", "Setup &lt;b&gt;steps&lt;/b&gt;"),
            ("Duplicate", "https://docs.python.org/3/", ""),
            ("Windows AI tools", "https://example.org/ai", ""),
            ("Bad", "javascript:alert(1)", ""),
        ))

    client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    monkeypatch.setattr(course_research.httpx, "AsyncClient", lambda **_kwargs: client)
    assert asyncio.run(course_research.find("Python installation", enabled=False)).status == "disabled"
    assert requests == []
    result = asyncio.run(course_research.find("Python installation", enabled=True))
    # Three bounded search queries plus one trusted full-text fetch.
    assert len(requests) == 4
    assert result.status == "available"
    assert result.search_status == "partial"
    assert [s.url for s in result.sources] == ["https://docs.python.org/3/"]
    assert result.sources[0].snippet == "Setup steps"
    assert result.sources[0].source_type == "official"
    assert result.evidence_chunks[0].text == "Python installation documentation."
    assert "menu" not in result.evidence_chunks[0].text
    assert result.evidence_chunks[0].content_hash
    assert result.failure_reason


def test_searxng_primary_falls_back_to_bing_and_records_query_status(monkeypatch):
    monkeypatch.setenv("LORE_SEARXNG_SEARCH_URL", "https://searx.example.org/search")
    monkeypatch.setattr(course_research, "is_fixture_mode", lambda: False)

    def serve(request):
        if request.url.host == "searx.example.org":
            return httpx.Response(503)
        if request.url.host == "www.bing.com":
            return httpx.Response(200, text=_rss(
                ("Python 官方文档", "https://docs.python.org/3/", "Python 官方文档与安装"),
            ))
        return httpx.Response(404)

    client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    monkeypatch.setattr(course_research.httpx, "AsyncClient", lambda **_kwargs: client)
    result = asyncio.run(course_research.find("Python installation", enabled=True))
    assert result.status == "available"
    assert result.provider == "searxng+bing"
    assert any(outcome.provider == "searxng" and outcome.status == "failed" for outcome in result.query_results)
    assert any(outcome.provider == "bing" and outcome.status == "ok" for outcome in result.query_results)
    assert result.sources[0].source_type == "official"


def test_all_search_failures_are_reported_without_leaking_internals(monkeypatch):
    monkeypatch.delenv("LORE_SEARXNG_SEARCH_URL", raising=False)
    monkeypatch.setattr(course_research, "is_fixture_mode", lambda: False)

    def serve(request):
        raise httpx.ConnectError("connection refused at secret internal host")

    client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    monkeypatch.setattr(course_research.httpx, "AsyncClient", lambda **_kwargs: client)
    result = asyncio.run(course_research.find("Python installation", enabled=True))
    assert result.status == "unavailable"
    assert result.search_status == "failed"
    assert "搜索服务暂时不可用" in result.failure_reason
    assert "secret internal host" not in result.failure_reason
    assert all(outcome.error and "secret internal" not in outcome.error for outcome in result.query_results)


def test_research_model_context_is_compact_and_load_rejects_old_parser(tmp_path):
    research = course_research.CourseResearch(
        status="available", search_status="ok", searched_on="2026-12-23",
        query_plan=["python official documentation"],
        query_results=[course_research.QueryOutcome(
            query="python official documentation", provider="bing", status="ok", result_count=1)],
        sources=[course_research.Source(
            title="Python docs", url="https://docs.python.org/3/", snippet="x" * 260)],
        research_summary="官方 1",
    )
    context = research.model_context()
    assert "query_plan" not in context and "query_results" not in context
    assert len(context["sources"][0]["snippet"]) == 180
    assert context["sources"][0]["source_type"] == "official"
    assert "parser_version" not in context
    (tmp_path / course_research.CONTEXT_FILE).write_text(json.dumps({
        "status": "available", "parser_version": "research.1", "sources": [],
    }), encoding="utf-8")
    assert course_research.load(tmp_path) is None


def test_course_saved_with_research_and_reused_by_lesson_roles(tmp_path, monkeypatch):
    from app import course_facts, course_fixtures, course_jobs, course_runtime

    inputs = {}
    original = course_fixtures.fixture

    def record(role, data):
        inputs[role] = data
        return original(role, data)

    monkeypatch.setattr(course_fixtures, "fixture", record)

    async def search(goal, *, enabled, subject=""):
        assert goal == "理解网络"
        assert enabled
        assert subject
        return course_research.CourseResearch(
            status="available", search_status="ok", searched_on="2026-12-16",
            sources=[course_research.Source(
                title="网络原理文档", url="https://example.org/network", snippet="演示如何记录请求",
            )],
        )

    monkeypatch.setattr(course_research, "find", search)
    monkeypatch.setattr(course_jobs, "database_path", lambda: tmp_path / "jobs.sqlite3")
    monkeypatch.setattr(course_runtime, "cache_path", lambda: tmp_path / "cache.sqlite3")
    with TestClient(desktop_app) as client:
        job_id = uuid4()
        response = client.put(f"/api/course-jobs/{job_id}", json={"goal": "理解网络", "web_search": True})
        assert response.status_code == 202, response.text
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            job = client.get(f"/api/course-jobs/{job_id}").json()
            if job["status"] == "ready":
                break
            if job["status"] in {"failed", "cancelled"}:
                raise AssertionError(job["error"])
            time.sleep(0.05)
        else:
            raise AssertionError("课程任务未在预期时间内完成")
        slug = job["course"]["target"]["slug"]
    base = config.DATA_DIR / "local" / "workspace" / ".learning" / "subjects" / slug
    saved_research = course_research.load(base)
    assert saved_research is not None
    assert [source.url for source in saved_research.sources] == ["https://example.org/network"]
    facts = course_facts.load(base)
    assert facts is not None
    assert facts.scope(1)["environment"] == facts.contract.environment
    for role in ("reverse_assess", "reverse_outline"):
        assert inputs[role]["research"]["sources"][0]["url"] == "https://example.org/network"
        assert inputs[role]["research"]["sources"][0]["snippet"] == "演示如何记录请求"


def test_flow_conversion_preserves_branches_and_leaves_code_examples_intact():
    demo = "````md\n~~~course-flow\n示例\n模型输入\n产出\n~~~\n````"
    converted = render_flows(f"{demo}\n\n~~~course-flow\n启动流程\n读取配置\n启动 A & B\n~~~\n")
    assert converted.startswith(demo)
    assert "caption: 启动流程" in converted
    assert "<desc>lore-flow:" in converted
    assert "2. 启动 A &amp; B</text>" in converted
    branch = "路由选择\na | decision | 有缓存？\nb | end | 读缓存\nc | end | 读取文件\na -> b | 有\na -> c | 无"
    rendered = render_flows(f"~~~course-flow\n{branch}\n~~~~~\n")
    assert "caption: 路由选择" in rendered
    assert "有缓存？　有 → 读缓存；无 → 读取文件" in rendered
    assert render_flows("先读取文件，再核对输出。") == "先读取文件，再核对输出。"
