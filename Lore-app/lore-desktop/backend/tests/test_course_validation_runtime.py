from __future__ import annotations

from types import SimpleNamespace

from app import course_validation_runtime as runtime


def _spec(code: str, expected: str = ""):
    return SimpleNamespace(
        activities=SimpleNamespace(
            apply=SimpleNamespace(sample_code=code, expected=expected),
        )
    )


def test_short_python_example_uses_bounded_execution(tmp_path):
    result = runtime.validate_lesson_spec(
        tmp_path,
        "测试课程",
        "cap.1",
        _spec("value = 2 + 3\nprint(value)", "5"),
    )

    assert result.status == "passed"
    assert result.execution_status == "passed"
    assert result.evidence[0].stdout == "5"


def test_full_project_python_example_uses_static_validation(tmp_path):
    code = """import sys

def main():
    with open(sys.argv[1], "r", encoding="utf-8") as handle:
        print(handle.read())

if __name__ == "__main__":
    main()
"""
    result = runtime.validate_lesson_spec(
        tmp_path,
        "测试课程",
        "cap.1",
        _spec(code, "不会在静态检查中比较输出"),
    )

    assert result.status == "passed"
    assert result.execution_status == "skipped"
    evidence = result.evidence[0]
    assert evidence.observations["execution_mode"] == "syntax_only"
    assert evidence.observations["ast_nodes"] > 0
    assert evidence.stdout == ""


def test_invalid_full_project_example_still_fails_static_validation(tmp_path):
    result = runtime.validate_lesson_spec(
        tmp_path,
        "测试课程",
        "cap.1",
        _spec("def broken(:\n    pass"),
    )

    assert result.status == "blocked"
    assert result.execution_status == "failed"
    assert "语法错误" in (result.evidence[0].error or "")
