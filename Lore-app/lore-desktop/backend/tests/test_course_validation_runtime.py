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


def test_programming_example_failure_reports_actual_and_expected(tmp_path):
    result = runtime.validate_lesson_spec(
        tmp_path,
        "测试课程",
        "cap.1",
        _spec('print("hello toolbox")', "output_text=hello toolbox\nexit_code=0"),
    )

    assert result.status == "failed"
    assert result.execution_status == "failed"
    error = result.evidence[0].error or ""
    assert "实际" in error and "hello toolbox" in error and "期望" in error


def test_legacy_multi_output_payload_compares_stdout_like_field(tmp_path):
    task = SimpleNamespace(
        sample_code='print("hello toolbox")',
        expected="output_text=hello toolbox\nexit_code=0",
        outputs=[
            SimpleNamespace(name="output_text", value="hello toolbox"),
            SimpleNamespace(name="exit_code", value="0"),
        ],
    )
    result = runtime.validate_lesson_spec(
        tmp_path, "测试课程", "cap.1", SimpleNamespace(activities=SimpleNamespace(apply=task)),
    )

    assert result.status == "passed"


def test_multiline_programming_output_passes_execution(tmp_path):
    result = runtime.validate_lesson_spec(
        tmp_path, "测试课程", "cap.1",
        _spec('print("line one")\nprint("line two")', "line one\nline two"),
    )

    assert result.status == "passed"
    assert result.evidence[0].stdout == "line one\nline two"


def test_lesson_without_actions_is_unverified_not_passed(tmp_path):
    result = runtime.validate_lesson_spec(tmp_path, "测试课程", "cap.1", _spec(""))

    assert result.status == "unverified"
    assert result.execution_status == "skipped"
    assert result.evidence == []
    summary = runtime.latest_summary(tmp_path)
    assert summary["status"] == "unverified"
    assert summary["execution_status"] == "skipped"
