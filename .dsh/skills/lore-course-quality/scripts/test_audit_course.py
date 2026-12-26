from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("audit_course.py")
sys.path.insert(0, str(SCRIPT.parent))
import audit_course  # noqa: E402


def _write_course(root: Path, *, template: bool = False, answer: int = -1, mismatch: bool = False) -> None:
    lessons = root / "lessons"
    lessons.mkdir(parents=True)
    open_line = "假设你手上有一份日志，想把它读出来。" if template else "日志读取是本课要解决的具体任务。"
    code = "\n```python\nprint('demo')\n```\n" if template else ""
    explain = (
        f"## 读取日志\n{open_line}"
        + "本段说明文件打开方式、编码含义、上下文管理器为何保证关闭文件，以及逐行迭代与一次性读取的差别。"
        + "再补充常见错误和排查顺序，确保读者能独立判断为何输出会出现换行或乱码。" * 10
        + code
    )
    example = (
        f"## 读取日志示例\n{open_line}"
        + "本段给出与讲解不同的文件格式、两行数据、动手步骤、预期输出和三条排错命令，"
        + "让读者在真实终端中验证自己的理解。" * 10
        + code
    )
    quiz = (
        "## 随堂自测\n\n"
        "[打开自测](0001-cap.1.quiz.json)"
    )
    (lessons / "0001-cap.1.md").write_text("\n".join([explain, example, quiz]), encoding="utf-8")
    mcq = [
        {
            "q": f"问题 {i}：下列关于日志读取的说法哪项正确？",
            "opts": ["选项甲", "选项乙", "选项丙", "选项丁"],
            "ans": i % 4 if answer < 0 else answer,
            "hint": "看本课讲解。",
            "why": "本课强调先确认编码与逐行迭代。",
            "tier": "基础",
        }
        for i in range(12)
    ]
    open_item = {
        "q": "在终端中读取样例日志并写出输出。",
        "kind": "开放题",
        "answer": "逐行输出三行日志。",
        "expected_output": "不同的输出。" if mismatch else "逐行输出三行日志。",
        "criteria": "输出三行。",
        "hint": "先切换目录。",
        "why": "验证逐行读取。",
        "tier": "迁移",
        "sample_code": "",
        "answer_policy": "exact",
        "tolerance": 0,
        "task_id": "cap.1.assessment",
        "fixture_id": "cap.1.assessment.input",
    }
    acceptance = {
        "q": "独立完成验收。",
        "kind": "开放题",
        "answer": "自行记载验收过程。",
        "criteria": "逐项核对。",
        "task_id": "final",
        "fixture_id": "final.input",
    }
    payload = {"随堂自测": mcq + [open_item], "独立验收": [acceptance]}
    (lessons / "0001-cap.1.quiz.json").write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")


class AuditCourseTest(unittest.TestCase):
    def test_empty_lessons_cannot_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            (Path(tmp) / "lessons").mkdir()
            report = audit_course.audit(Path(tmp))
            self.assertFalse(report["passed"])
            self.assertIn("no_lessons", {i["code"] for i in report["issues"]})

    def test_position_checks_use_available_options(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_course(root)
            quiz = root / "lessons" / "0001-cap.1.quiz.json"
            for width in range(2, 6):
                questions = [{"q": str(i), "opts": list("ABCDE"[:width]), "ans": i % width}
                             for i in range(20)]
                quiz.write_text(json.dumps({"quiz": questions}), encoding="utf-8")
                self.assertTrue(audit_course.audit(root)["passed"], width)
            for item in questions:
                item["ans"] %= 4
            quiz.write_text(json.dumps({"quiz": questions}), encoding="utf-8")
            issues = audit_course.audit(root)["issues"]
            self.assertIn("mcq_answer_position_unused", {i["code"] for i in issues})

    def test_binary_position_bias(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_course(root)
            quiz = root / "lessons" / "0001-cap.1.quiz.json"
            for majority, passes in ((6, True), (9, False)):
                questions = [{"q": str(i), "opts": list("AB"), "ans": int(i < majority)}
                             for i in range(11)]
                quiz.write_text(json.dumps({"quiz": questions}), encoding="utf-8")
                self.assertEqual(audit_course.audit(root)["passed"], passes)

    def test_mixed_widths_and_invalid_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_course(root)
            quiz = root / "lessons" / "0001-cap.1.quiz.json"
            questions = [{"q": str(i), "opts": list("AB"), "ans": i % 2} for i in range(20)]
            questions.extend({"q": "四选一", "opts": list("ABCD"), "ans": 0} for _ in range(12))
            questions.append({"q": "越界", "opts": list("AB"), "ans": 2})
            quiz.write_text(json.dumps({"quiz": questions}), encoding="utf-8")
            codes = {i["code"] for i in audit_course.audit(root)["issues"]}
            self.assertEqual(codes, {"mcq_answer_position_bias", "mcq_answer_out_of_range"})

    def test_clean_course_passes_and_independent_acceptance_is_not_compared(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_course(Path(tmp))
            report = audit_course.audit(Path(tmp))
            self.assertTrue(report["passed"], report["issues"])
            self.assertEqual(report["summary"]["open_answer_mismatches"], 0)
            self.assertEqual(report["summary"]["independent_acceptance_items"], 1)

    def test_template_openings_answer_bias_template_code_and_mismatch_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_course(Path(tmp), template=True, answer=0, mismatch=True)
            report = audit_course.audit(Path(tmp))
            codes = {issue["code"] for issue in report["issues"]}
            self.assertIn("template_opening_ratio", codes)
            self.assertIn("shared_template_code_example", codes)
            self.assertIn("mcq_answer_position_bias", codes)
            self.assertIn("open_answer_mismatch", codes)
            self.assertFalse(report["passed"])

    def test_answer_distribution_across_four_positions_passes_bias_check(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_course(Path(tmp), answer=-1)
            report = audit_course.audit(Path(tmp))
            self.assertEqual(report["summary"]["correct_option_distribution"], {"0": 3, "1": 3, "2": 3, "3": 3})
            self.assertNotIn("mcq_answer_position_bias", {issue["code"] for issue in report["issues"]})
            self.assertNotIn("mcq_answer_position_unused", {issue["code"] for issue in report["issues"]})

    def test_cli_check_exit_code_and_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            _write_course(Path(tmp), template=True, answer=0)
            run = subprocess.run(
                [sys.executable, str(SCRIPT), tmp, "--json", "--check"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(run.returncode, 1)
            payload = json.loads(run.stdout)
            self.assertGreater(len(payload["issues"]), 0)

    def test_missing_lessons_dir_is_error(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            run = subprocess.run(
                [sys.executable, str(SCRIPT), tmp, "--check"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(run.returncode, 2)


if __name__ == "__main__":
    unittest.main()
