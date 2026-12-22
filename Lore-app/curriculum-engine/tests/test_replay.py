from __future__ import annotations

import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


@pytest.fixture(scope="module")
def runtime():
    if not (ROOT / ".runs/python-3.13.15-wasi.zip").exists():
        pytest.skip("optional CPython WASI archive not provisioned")
    from wasi_replay import IsolatedPython
    with IsolatedPython(ROOT / ".runs") as sandbox:
        yield sandbox


def test_output_and_report_are_both_observed(runtime):
    program = ("text = open('data.txt', encoding='utf-8').read()\nprint(text)\n"
               "with open('report.txt','w',encoding='utf-8') as out:\n    out.write(text)")
    snapshot = {"main.py": program, "input": "data.txt", "text": "甲\r\n乙", "stdout": "甲\n乙\n", "report": "甲\n乙"}
    assert runtime.check(snapshot) == []
    assert len(runtime.check(dict(snapshot, stdout="wrong", report="wrong"))) == 2


@pytest.mark.parametrize("code", ["open('../private.txt').read()", "open('/lib/new','w')",
                                  "import socket; socket.socket()", "while True: pass",
                                  "print('X'*100000)", "print('X'*200000000)"])
def test_replay_rejects_unsafe_or_unbounded_programs(runtime, code):
    assert runtime.check({"main.py": code, "input": None, "text": "", "stdout": "", "report": None})
