from __future__ import annotations

import asyncio

from app import llm, produce, roles
from app.lesson_quality import readability_problems, review_lesson


def test_readability_flags_template_repetition_but_accepts_a_short_example():
    repeated = "打开终端后检查当前工作目录，再运行脚本并观察第一行输出，确认这行输出和脚本中的字符串一致，然后记录你在终端中看到的文字。"
    draft = f"## 学习目标\n{repeated}\n## 最短步骤\n{repeated}\n## 本课小结\n{repeated}"
    assert len(readability_problems(draft)) == 2
    assert readability_problems("## 观察结果\n" + repeated * 10)
    assert readability_problems("## 运行脚本\n将以下代码保存为 `hello.py`。\n\n"
                                "```python\nprint('你好')\n```\n\n"
                                "运行 `python hello.py`，终端会输出「你好」。") == []



def test_lesson_quality_reports_choice_and_python_issues():
    source = "## 运行\n\n~~~python\nprint(1)\nif True print(2)\n~~~\n"
    pool = {
        "练习": [
            {"q": "一", "opts": ["A", "A"], "ans": 0},
            {"q": "一", "opts": ["A", "B"], "ans": 0, "why": "说明"},
            {"q": "三", "opts": ["A", "B"], "ans": 0, "why": "说明"},
            {"q": "四", "opts": ["A", "B"], "ans": True, "why": "说明"},
        ],
        "独立验收": [{"q": "提交结果", "criteria": "一项"}],
    }
    findings = review_lesson(source, pool)
    assert {"code": "python_syntax", "line": 5} in findings
    assert {"code": "same_choice_position", "count": 3} in findings
    assert {item["code"] for item in findings} == {
        "python_syntax", "choice_options", "choice_explanation", "duplicate_question",
        "choice_answer", "checkpoint_evidence", "same_choice_position",
    }


def test_compact_quiz_keeps_file_paths_and_anchor_context():
    prompt = (
        "【题目文件】lessons/0001-first.quiz.json\n【课件内容文件全文（内容）】\n"
        "## 例子\n" + "较长的前文" * 300
        + "\n观察实际结果\n::: quiz L1 锚点：观察结果\n:::\n"
    )
    compact = produce._compact_delivery("produce_quiz", prompt)
    assert len(compact) < len(prompt)
    assert all(value in compact for value in (
        "lessons/0001-first.quiz.json", "观察实际结果", "::: quiz L1 锚点：观察结果",
    ))


def test_empty_quiz_has_one_compact_retry(monkeypatch):
    monkeypatch.setattr(llm, "is_fixture_mode", lambda: False)
    calls = []
    events = []

    async def empty(_provider, route, values, **options):
        calls.append((route, values, options))
        raise llm.EmptyModelResponse("No text")

    async def emit(event):
        events.append(event)

    monkeypatch.setattr(roles, "dispatch_role", empty)
    result = asyncio.run(produce.dispatch(
        {}, "produce_quiz", "【课件内容文件全文】\n" + "正文" * 700, lambda _: {}, emit,
        use_role_tools=False,
    ))
    assert result is None
    assert len(calls) == 2 and all(call[2]["course_budget"] for call in calls)
    assert len(calls[1][1]) < len(calls[0][1])
    assert [event.get("code") for event in events if event["event"] in {"retry", "error"}] == [
        "compact_delivery", "role_empty",
    ]
