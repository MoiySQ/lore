from pathlib import Path

from app.glossary import load, parse
from types import SimpleNamespace
from app.glossary import render_from_facts


def test_parse_template_glossary():
    entries = parse(
        "# 网络 Glossary\n\n说明\n\n## 待掌握\n\n"
        "**TCP 三次握手**:\n建立连接时交换三个报文。\n_Avoid_: SYN 握手、三次握手\n\n"
        "## 已掌握\n\n**封装**:\n能指出首部与载荷。\n"
    )
    assert [entry.term for entry in entries] == ["TCP 三次握手", "封装"]
    assert entries[0].aliases == ("SYN 握手", "三次握手")
    assert entries[1].status == "已掌握"


def test_load_missing_glossary(tmp_path: Path):
    assert load(tmp_path) == []


def test_render_from_facts_contains_course_terms():
    facts = SimpleNamespace(
        contract=SimpleNamespace(known=["Python 基础"], environment="本地工作区"),
        plan=SimpleNamespace(
            capabilities=[SimpleNamespace(name="读取文件", evidence="成功读取示例文件")],
            project=SimpleNamespace(
                interfaces=[], formats=[],
                environments=[SimpleNamespace(name="Python 环境", kind="python_runtime",
                                               purpose="运行课程代码")],
            ),
        ),
    )
    output = render_from_facts(facts)
    assert "# 课程名词库" in output
    assert "**读取文件**:" in output
    assert "**Python 环境**:" in output
