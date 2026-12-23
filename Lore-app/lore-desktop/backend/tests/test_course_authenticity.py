from __future__ import annotations

from pathlib import Path

import pytest

from app import course_authenticity as authenticity
from app.course_compiler import check_lab_files
from app.course_environments import cards
from app.course_facts import EnvironmentSpec


def test_external_environment_never_reports_ready_even_with_stale_state(tmp_path: Path):
    base = tmp_path / "course"
    (base / ".lore" / "environments" / "win").mkdir(parents=True)
    (base / ".lore" / "environments" / "win" / "state.json").write_text(
        '{"status":"ready","entry_url":"http://127.0.0.1:8123"}', encoding="utf-8"
    )
    spec = EnvironmentSpec(
        id="win", name="Windows 内核调试", kind="external", purpose="自备虚拟机与 WinDbg",
        runtime="external", setup=["安装 Windows 与 WinDbg"], verify=["能打开内核调试会话"],
    )
    result = cards(base, "demo", [spec])[0]
    assert result["status"] == "external"
    assert result["external"] is True
    assert result["can_open"] is False
    assert result["entry_url"] is None
    assert result["setup"] == ["安装 Windows 与 WinDbg"]
    assert all(result["actions"].values()) is False
    assert result["warnings"]


def test_text_issues_finds_placeholder_and_count_mismatch():
    placeholder = "七个阶段可概括为：环境准备、结构分析、请求传递、完成回写、清理。其余阶段按课程定义确认。"
    problems = authenticity.text_issues(placeholder)
    assert any("只列出 5 个" in item["issue"] for item in problems)
    assert any("占位" in item["issue"] for item in problems)
    assert authenticity.text_issues("本课提供清晰的学习路径，共三个阶段：观察、分析、验证。") == []
    # “三部分；”后面是接下来的动作，不是对三部分的枚举；不能把分号后的
    # 普通叙述误算成清单。真实课件里这条误报曾让局部修订反复空转。
    prose = (
        "上一课你已经能用 split(maxsplit=2) 把一行拆成三部分；"
        "本课要做的，是把这三部分装进一个字典，再把所有字典放进列表，方便后面统计和筛选。"
    )
    assert authenticity.text_issues(prose) == []
    # 没有冒号/列举动词的数量表述不应被当作清单开头。
    assert authenticity.text_issues("把一条记录拆成四个部分，然后依次讲解。") == []
    # 显式列举仍然要检查数量是否与清单一致。
    mismatch = authenticity.text_issues("三个步骤：读取、解析、统计、导出。")
    assert any("只列出 4 个" in item["issue"] for item in mismatch)


def test_claim_issues_rejects_undeliverable_materials_and_allows_plain_prose():
    claim = "课程提供驱动样本 sample.sys 和 WinDbg 调试符号。"
    problems = authenticity.claim_issues(claim, ["notes.txt"])
    assert any("无法包含" in item["issue"] for item in problems)
    # “课程提供学习目标”不是材料声明。
    assert authenticity.claim_issues("课程提供清晰的学习目标。", []) == []
    # 声称提供文本材料但没有任何随课文件，仍会被拦住。
    assert authenticity.claim_issues("课程提供日志文件 access.log。", [])
    # 明确否定“课程发放了样本”是诚实声明，不应误报。
    assert authenticity.claim_issues("本跟踪不是真实样本，也不代表课程发放了驱动样本、符号或虚拟机。", []) == []


def test_lab_files_only_accept_safe_text_paths():
    assert check_lab_files({"data/access.log": "GET /admin\n"}) == {"data/access.log": "GET /admin\n"}
    for bad in ("../secret.txt", "C:/tmp/a.txt", ".lore/state.json", "README.md", "driver.sys", "sample.exe"):
        with pytest.raises(ValueError):
            check_lab_files({bad: "text"})
    with pytest.raises(ValueError):
        check_lab_files({"big.txt": "x" * 12001})


def test_environment_issues_flags_managed_environment_requiring_external_tool():
    env = {"id": "lab", "name": "Python 实验", "kind": "python_runtime",
           "purpose": "使用 WinDbg 分析崩溃", "setup": ["pip install -r requirements.txt"], "verify": ["python app.py"]}
    problems = authenticity.environment_issues([env], "")
    assert any(item["field"] == "kind" and "windbg" in item["issue"].casefold() for item in problems)



def test_claim_issues_ignores_negated_disclaimer():
    from app.course_authenticity import claim_issues

    assert claim_issues("使用自备的样例日志目录（需自行准备，课程不随课发放样例文件）或自建目录。", []) == []
    assert claim_issues("课程不提供随课样例文件，学员需自备。", []) == []
    flagged = claim_issues("使用课程提供的样例日志目录运行测试。", [])
    assert flagged and flagged[0]["issue"] == "声称课程提供随课材料，但本课没有任何随课文件"
