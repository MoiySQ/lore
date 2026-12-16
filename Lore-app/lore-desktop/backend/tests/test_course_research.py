from __future__ import annotations

import asyncio

import httpx
from fastapi.testclient import TestClient

from app import course_research, curriculum_store, produce
from app.lesson_visuals import render_flows
from app.main import app


def test_search_bounds_deduplicates_and_continues_on_failed_engine_request(monkeypatch):
    monkeypatch.delenv("STUDYMATE_SEARXNG_SEARCH_URL", raising=False)
    monkeypatch.setattr(course_research, "is_fixture_mode", lambda: False)
    requests = []

    def serve(request):
        requests.append(request)
        if "official" not in request.url.params["q"]:
            return httpx.Response(503)
        return httpx.Response(200, text="""
            <rss><channel>
              <item><title>Python docs</title><link>https://docs.python.org/3/#install</link>
                <description>Setup &lt;b&gt;steps&lt;/b&gt;</description></item>
              <item><title>Duplicate</title><link>https://docs.python.org/3/</link></item>
              <item><title>Bad</title><link>javascript:alert(1)</link></item>
            </channel></rss>
        """)

    client = httpx.AsyncClient(transport=httpx.MockTransport(serve))
    monkeypatch.setattr(course_research.httpx, "AsyncClient", lambda **_kwargs: client)
    assert asyncio.run(course_research.find("Python installation", enabled=False)).status == "disabled"
    assert requests == []
    result = asyncio.run(course_research.find("Python installation", enabled=True))
    assert len(requests) == 2
    assert result.status == "available"
    assert result.sources == [course_research.Source(
        title="Python docs", url="https://docs.python.org/3/", snippet="Setup steps",
    )]


def test_course_saved_with_research_and_reused_by_lesson_roles(tmp_path, monkeypatch):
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
    node = result["curriculum"]["nodes"][0]
    lesson = produce.content_values(base, slug, node, 1)
    quiz = produce.quiz_values(base, slug, node, 1, "")
    assert "浏览器开发者工具的网络面板" in lesson and "浏览器开发者工具的网络面板" in quiz
    assert "https://example.org/network" in lesson and "演示如何记录请求" in lesson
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
