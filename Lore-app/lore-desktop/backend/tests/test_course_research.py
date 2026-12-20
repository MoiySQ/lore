from __future__ import annotations

import asyncio

import httpx
from fastapi.testclient import TestClient

from app import course_research, curriculum_store, produce
from app.lesson_visuals import render_flows
from app.main import app


def test_search_bounds_deduplicates_and_continues_on_failed_engine_request(monkeypatch):
    monkeypatch.delenv("LORE_SEARXNG_SEARCH_URL", raising=False)
    monkeypatch.setattr(course_research, "is_fixture_mode", lambda: False)
    requests = []

    def serve(request):
        requests.append(request)
        if request.url.host == "docs.python.org":
            return httpx.Response(200, text="<html><p>Python installation documentation.</p></html>",
                                  headers={"content-type": "text/html"})
        if "official" not in request.url.params["q"]:
            return httpx.Response(503)
        return httpx.Response(200, text="""
            <rss><channel>
              <item><title>Python docs</title><link>https://docs.python.org/3/#install</link>
                <description>Setup &lt;b&gt;steps&lt;/b&gt;</description></item>
              <item><title>Duplicate</title><link>https://docs.python.org/3/</link></item>
              <item><title>Windows AI tools</title><link>https://example.org/ai</link></item>
              <item><title>Bad</title><link>javascript:alert(1)</link></item>
            </channel></rss>
        """)

    client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    monkeypatch.setattr(course_research.httpx, "AsyncClient", lambda **_kwargs: client)
    assert asyncio.run(course_research.find("Python installation", enabled=False)).status == "disabled"
    assert requests == []
    result = asyncio.run(course_research.find("Python installation", enabled=True))
    assert len(requests) == 3
    assert result.status == "available"
    assert result.sources == [course_research.Source(
        title="Python docs", url="https://docs.python.org/3/", snippet="Setup steps",
    )]
    assert result.evidence_chunks[0].text == "Python installation documentation."
    assert result.evidence_chunks[0].content_hash


def test_search_checks_topic_even_when_platform_matches():
    goal = "我零基础，用 Windows 学 Python 做日志统计，导出 CSV"
    source = course_research.Source(title="Windows CSV 工具", url="https://example.org/")
    assert not course_research._relevant(goal, source)
    assert course_research._relevant(goal, source.model_copy(update={"snippet": "在 Windows 上运行 Python3"}))
    assert not course_research._relevant("我想学习线性代数", source)
    assert course_research._relevant("我想学习线性代数", source.model_copy(update={"title": "线性代数教程"}))


def test_windows_guide_and_empty_search_results(monkeypatch):
    monkeypatch.delenv("LORE_SEARXNG_SEARCH_URL", raising=False)
    monkeypatch.setattr(course_research, "is_fixture_mode", lambda: False)
    async_client = httpx.AsyncClient
    for status in (200, 503):
        def serve(request):
            if request.url.host == "docs.python.org":
                return httpx.Response(status, text="<title>Windows &#8212; Python 文档</title>")
            return httpx.Response(200, text="<rss><channel><item><title>无关内容</title>"
                                           "<link>https://example.org/</link></item></channel></rss>")

        client = async_client(transport=httpx.MockTransport(serve))
        monkeypatch.setattr(course_research.httpx, "AsyncClient", lambda **_kwargs: client)
        result = asyncio.run(course_research.find("Windows 上学 Python", enabled=True))
        assert result.status == ("available" if status == 200 else "unavailable")
        assert [s.title for s in result.sources] == (["Windows — Python 文档"] if status == 200 else [])


def test_course_saved_with_research_and_reused_by_lesson_roles(tmp_path, monkeypatch):
    from app import course_facts, course_fixtures

    inputs = {}
    original = course_fixtures.fixture

    def record(role, data):
        inputs[role] = data
        return original(role, data)

    monkeypatch.setattr(course_fixtures, "fixture", record)
    async def search(goal, *, enabled):
        assert goal == "理解网络"
        assert enabled
        return course_research.CourseResearch(
            status="available", searched_on="2026-12-16",
            sources=[course_research.Source(
                title="网络原理文档", url="https://example.org/network", snippet="演示如何记录请求",
            )],
        )

    monkeypatch.setattr(course_research, "find", search)
    params = {"workspace": str(tmp_path)}
    with TestClient(app) as client:
        response = client.post("/api/courses/learn", params=params, json={"goal": "理解网络"})
        assert response.is_success, response.text
        result = response.json()
        slug = result["summary"]["slug"]
        course = client.get(f"/api/courses/{slug}", params=params).json()
        assert course["research"]["sources"] == [{"title": "网络原理文档", "url": "https://example.org/network"}]
    base = tmp_path / ".learning" / "subjects" / slug
    facts = course_facts.load(base)
    assert facts.scope(1)["environment"] == facts.contract.environment
    for role in ("project", "discipline", "teaching"):
        assert inputs[role]["research"]["sources"][0]["url"] == "https://example.org/network"
        assert inputs[role]["research"]["sources"][0]["snippet"] == "演示如何记录请求"
    assert curriculum_store.validate_curriculum(result["curriculum"]) == []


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
