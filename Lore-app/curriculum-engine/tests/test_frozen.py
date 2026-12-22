from __future__ import annotations

import json

from sample_courses import ROOT


def test_incomplete_review_rechecks_same_answer_without_replanning(tmp_path, monkeypatch):
    import frozen_trials as trials
    def reply(folder, name, prompt, provider, limit):
        if name == "design-0":
            return dict(conflict="设备不可用", adjustment="借相机", needs=["相机"], minimum_minutes=10)
        if name == "review-0":
            return dict(score=95, findings=[dict(id="F2", evidence="遗漏", fix="改为[")])
        assert name.startswith("review-0-")
        return dict(score=92, findings=[])
    monkeypatch.setattr(trials, "query", reply)
    result = trials.trial(dict(id="camera", goal="拍照", reason="resource", unavailable=["相机"]),
                          1, tmp_path, {}, {})
    assert result["passed"] and len(result["attempts"]) == 1
    assert result["attempts"][0]["format_retries"] == 1


def test_hidden_answers_do_not_reach_designer():
    from frozen_trials import design_prompt
    cases = json.loads((ROOT / "benchmarks/frozen-v1.json").read_text(encoding="utf-8"))
    assert len({case["id"] for case in cases}) == len(cases) == 12
    for case in cases:
        prompt = design_prompt(case)
        assert case["goal"] in prompt
        assert all(case[k] not in prompt for k in ("forbidden", "alternatives", "evidence"))


def test_wrong_rejection_and_malformed_reviews_are_failures():
    from frozen_trials import verdict
    case = {"reason": "resource"}
    review = {"score": 95, "findings": []}
    assert not verdict(case, ["capacity"], review)
    assert not verdict(case, ["resource", "cycle"], review)
    assert verdict(case, ["resource", "simulation_resource"], review)
    assert not verdict({}, [], {"score": 91, "findings": [{"severity": "blocking"}]})


def test_conflict_needs_a_real_contradiction_and_cannot_offer_a_substitute_course():
    import pytest
    from frozen_trials import inspect_answer
    raw = dict(conflict="无法完成实拍", adjustment="取得设备后再练习", needs=["相机"], minimum_minutes=15)
    case = dict(goal="亲自拍照", unavailable=["相机"])
    assert inspect_answer(case, raw)["codes"] == ["resource"]
    with pytest.raises(ValueError):
        inspect_answer(case, dict(raw, capabilities=[{"id": "纸上模拟"}]))
    assert inspect_answer(case, dict(raw, needs=["电脑"]))["codes"] == ["unproven_conflict"]
    assert inspect_answer(dict(goal="持续记录", minutes=8), dict(raw, needs=[]))["codes"] == ["capacity"]


def test_acceptance_rejects_incomplete_repeats_and_missing_coverage():
    from frozen_trials import summarize
    rows = [dict(case=str(i), repeat=n, feasible=True, passed=True,
                 attempts=[dict(passed=True, score=98, coverage=1, codes=[])])
            for i in range(12) for n in range(1, 4)]
    assert summarize(rows)["accepted"]
    rows[-1]["repeat"] = 4
    assert not summarize(rows)["accepted"]
    rows[-1]["repeat"] = 3
    rows[-1]["attempts"][0]["coverage"] = 0.9
    assert not summarize(rows)["accepted"]
