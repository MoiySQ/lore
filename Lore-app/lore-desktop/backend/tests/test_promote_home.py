"""落点会话自动关联、工作区主页只读服务、打回卡原因（fixture 模式）。"""
from __future__ import annotations

import pytest
from fastapi import HTTPException

from app import storage
from app import course_facts
from app.routers import home as home_router


# ---------- 工作区主页 ----------


def test_home_serves_workspace_export_and_files(client, cs):
    """Lore runtime：/api/home 按需导出工作区，根文件路由仍可读且越界防护完好。"""
    ws = cs.workspace_dir()
    client.post("/api/courses", json={"name": "主页测试", "slug": "iso-home"})
    subject = cs.subject_dir("iso-home")
    facts = course_facts.load(subject)
    assert facts is not None
    plan = facts.plan.model_copy(update={"project": facts.plan.project.model_copy(update={"files": ["README.md"]})})
    course_facts.save(subject, facts.model_copy(update={"plan": plan}))
    (subject / "README.md").write_text("# 主页测试项目\n", encoding="utf-8")
    (subject / "lessons").mkdir(exist_ok=True)
    (subject / "lessons" / "0001-orientation.md").write_text(
        "---\ntitle: 课程导览\ngoal: 理解课程目标与学习路径\n---\n\n# 课程导览\n",
        encoding="utf-8",
    )

    r = client.get("/api/home")
    assert r.status_code == 200, r.text
    assert r.headers["content-type"].startswith("text/html")
    # 产物确实落到了导出缓存目录
    from app.config import DATA_DIR

    assert (DATA_DIR / "exports" / "_home" / "index.html").is_file()

    (ws / ".learning" / "assets").mkdir(parents=True, exist_ok=True)
    (ws / ".learning" / "assets" / "theme.css").write_text("body{}", encoding="utf-8")
    r2 = client.get("/api/home/.learning/assets/theme.css")
    assert r2.status_code == 200, r2.text
    assert r2.text == "body{}"
    assert r2.headers["content-type"].startswith("text/css")


def test_home_reading_serves_export_url(client, cs):
    """/api/home/reading：「我的课程」嵌入入口——按需导出并返回 URL，二次命中缓存。

    曾经前端硬编码 /api/exports/_home/index.html 且无任何调用方触发导出，全新
    data/exports 下必 404 白屏；本用例钉住「reading 拿 URL 再嵌」的契约。
    """
    ws = cs.workspace_dir()
    client.post("/api/courses", json={"name": "主页阅读测试", "slug": "iso-home-reading"})
    subject = cs.subject_dir("iso-home-reading")
    facts = course_facts.load(subject)
    assert facts is not None
    plan = facts.plan.model_copy(update={"project": facts.plan.project.model_copy(update={"files": ["README.md"]})})
    course_facts.save(subject, facts.model_copy(update={"plan": plan}))
    (subject / "README.md").write_text("# 主页阅读项目\n", encoding="utf-8")
    (subject / "lessons").mkdir(exist_ok=True)
    (subject / "lessons" / "0001-orientation.md").write_text(
        "---\ntitle: 课程导览\ngoal: 理解课程目标与学习路径\n---\n\n# 课程导览\n",
        encoding="utf-8",
    )

    r = client.get("/api/home/reading")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["url"] == "/api/exports/_home/index.html"

    from app.config import DATA_DIR

    assert (DATA_DIR / "exports" / "_home" / "index.html").is_file()

    r2 = client.get("/api/home/reading")
    assert r2.status_code == 200, r2.text
    assert r2.json()["fresh"] is True

    # 来源工作区标记不符（模拟换工作区）→ 缓存作废强制重导，不吃旧区产物
    from pathlib import Path

    marker = DATA_DIR / "exports" / "._home.workspace"
    assert marker.is_file()
    marker.write_text(str(Path(marker.read_text(encoding="utf-8").strip()).parent / "elsewhere"), encoding="utf-8")
    r3 = client.get("/api/home/reading")
    assert r3.status_code == 200, r3.text
    assert r3.json()["fresh"] is False


def test_home_rejects_traversal(client):
    # 词法拒绝（直接调处理函数，避开 HTTP 客户端对 `..` 的归一化）
    with pytest.raises(HTTPException) as excinfo:
        home_router.get_home_file("../secret.txt")
    assert excinfo.value.status_code == 400
    # 编码形态经客户端同样不放行
    r = client.get("/api/home/%2e%2e/secret.txt")
    assert r.status_code == 400, r.status_code
