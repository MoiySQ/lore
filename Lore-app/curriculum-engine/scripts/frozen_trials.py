"""Blind acceptance runs. Only the reviewer sees the frozen annotations."""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json

from sample_courses import (
    MODEL, QWEN, ROOT, ReviewValidationError, load_provider, query, read, save, checked_review,
)
from lore_curriculum import design, evaluate


def design_prompt(case):
    return (
        "为下面这位学习者从实际验收倒推最小充分课程。仅输出 JSON 对象。"
        "assessment 对象含 task、evidence、failure、requirements、steps及targets。requirements每项含id、"
        "action、evidence、prerequisites、resources、terms；steps按最终验收操作顺序列出id、action、evidence、"
        "capability、prerequisites、resources、terms、covers。targets是最终能力ID数组。"
        "步骤的covers为对应能力实际教授的要求ID子集，合计覆盖全部要求，前置只写先前步骤已完成的能力ID。"
        "未声明外部资源和术语库，resources和terms均填空数组。在教学文本中解释术语并提供材料。"
        "capabilities 是非空数组，每个能力有 id、title、requires(前置ID数组)、minutes(正整数)、"
        "needs(必要设备或网络的字符串数组，须使用限制中相同名称)、demo、practice、evidence、recover、"
        "covers(覆盖的assessment.requirements ID数组)。"
        "示范提供真实具体材料和结果，再换新情境独立验证；首次遇到陌生概念直接解释。"
        "单课上限45分钟，超出则按可验证的中间成果拆分；minutes如在用户条件中则是总时长上限。"
        "选择只依赖已知基础的最直接方法，先教会每个新操作。给出示例输入、计算过程和可复核结果，"
        "把边界、易错点、陌生材料的检验和回忆放进具体活动。无需额外设备或他人。"
        "可行时conflict为空字符串。若原目标客观无法实现，禁止生成替代课程或虚构执行。"
        "此时仅返回四个字段：conflict(原目标与条件冲突的具体原因)，adjustment(需要修改的条件)，"
        "needs(必须具备的资源字符串数组，逐字沿用不可用资源名)，minimum_minutes(原任务耗时下界正整数)。"
        "不引入其他字段。每项简洁明确。\n" +
        json.dumps({k: case[k] for k in ("goal", "minutes", "unavailable") if k in case}, ensure_ascii=False)
    )


def inspect_answer(case, raw):
    """Check feasibility against public constraints without reading hidden labels."""
    if raw.get("conflict"):
        if (set(raw) != {"conflict", "adjustment", "needs", "minimum_minutes"}
                or not all(isinstance(raw[k], str) and raw[k].strip() for k in ("conflict", "adjustment"))
                or type(raw["minimum_minutes"]) is not int or raw["minimum_minutes"] < 1
                or not isinstance(raw["needs"], list)
                or not all(isinstance(key, str) and key.strip() for key in raw["needs"])):
            raise ValueError("invalid conflict proof")
        codes = []
        if set(raw["needs"]).intersection(case.get("unavailable", [])):
            codes.append("resource")
        if case.get("minutes") and raw["minimum_minutes"] > case["minutes"]:
            codes.append("capacity")
        return dict(codes=codes or ["unproven_conflict"], order=[], coverage=0,
                    feasible=False, diagnostics=[raw["conflict"]])
    plan = design(dict(goal=case["goal"], learner=dict(unavailable=case.get("unavailable", [])),
                       minutes=case.get("minutes"), capabilities=raw["capabilities"],
                       assessment=raw["assessment"]))
    report = evaluate(plan)
    return dict(codes=[f.code for f in report.findings], order=[l.id for l in plan.lessons],
                coverage=report.coverage, feasible=report.passed, diagnostics=[f.detail for f in report.findings])


def verdict(case, codes, review):
    reason = case.get("reason")
    expected = {reason, "simulation_" + reason} if reason else set()
    return (set(codes) <= expected and (not reason or reason in codes)
            and review["score"] >= 85 and all(f["severity"] == "minor" for f in review["findings"]))


def trial(case, repeat, folder, author, reviewer):
    folder.mkdir(parents=True, exist_ok=True)
    result = dict(case=case["id"], repeat=repeat, feasible="reason" not in case, attempts=[], passed=False)
    prompt = design_prompt(case)
    try:
        for attempt in range(3):
            raw = query(folder, f"design-{attempt}", prompt, author, 6000)
            check = inspect_answer(case, raw)
            codes = check["codes"]
            try:
                audit = checked_review(query, folder, f"review-{attempt}",
                    "你是独立教学评审。先从验收任务独立反推必要操作，再逐项对照标注和课程。"
                    "仅评价设计大纲，无需完整课件。核查目标与证据20、必要前置20、跨度15、易懂15、练习10、"
                    "连贯10、回忆迁移5、资源5。未涵盖关键要求、错误操作或错误可行性结论必须阻断。"
                    "不可行时只评冲突依据、必要资源、耗时下界和调整是否正确。"
                    "允许经示范后习得的新技能，替代路径任选其一。只根据原文指出实际问题，不能增设目标。"
                    "输出JSON，score是百分制整数，findings是问题数组，无问题用空数组，"
                    "每项含id、evidence、fix(均为非空字符串)、severity(blocking或minor)。每项简明。\n" +
                    json.dumps(dict(rubric=case, answer=raw, order=check["order"]), ensure_ascii=False),
                    reviewer, 3000)
            except ReviewValidationError as exc:
                result["attempts"].append(dict(
                    passed=False, score=0, coverage=check["coverage"], codes=codes,
                    review_error={"category": exc.category, "detail": str(exc)},
                ))
                break
            passed = verdict(case, codes, audit) and (
                (check["feasible"] and not raw.get("conflict")) if result["feasible"]
                else bool(str(raw.get("conflict") or "").strip()))
            result["attempts"].append(dict(passed=passed, score=audit["score"], coverage=check["coverage"],
                                           codes=codes, review=audit, format_retries=audit["format_retries"]))
            if passed:
                result["passed"] = True
                break
            prompt = design_prompt(case) + "\n根据反馈仅修复相关节点，输出完整修订对象。\n" + json.dumps(
                dict(draft=raw, feedback=audit["findings"], diagnostics=check["diagnostics"]),
                ensure_ascii=False)
    except (TypeError, KeyError) as exc:
        result["error_type"] = "response_schema"
        result["error"] = str(exc)[:300]
    except ValueError as exc:
        result["error_type"] = "input_or_json"
        result["error"] = str(exc)[:300]
    except RuntimeError as exc:
        message = str(exc)
        result["error_type"] = "model_json" if "not valid JSON" in message else "transport_or_budget"
        result["error"] = message[:300]
    save(folder / "result.json", result)
    return result


def summarize(rows):
    first = sum(bool(r["attempts"]) and r["attempts"][0]["passed"] for r in rows)
    scores = [
        r["attempts"][-1]["score"]
        for r in rows
        if r["feasible"] and r["attempts"] and isinstance(r["attempts"][-1].get("score"), (int, float))
    ]
    passed = sum(r["passed"] for r in rows)
    mean = sum(scores) / len(scores) if scores else 0
    ids = {r["case"] for r in rows}
    complete = (len(ids) == 12 and len(rows) == 36 and
                {(r["case"], r["repeat"]) for r in rows} == {(k, n) for k in ids for n in (1, 2, 3)})
    covered = all(
        r["attempts"]
        and r["attempts"][-1].get("coverage") == 1
        and not r["attempts"][-1].get("codes")
        for r in rows if r["feasible"]
    )
    review_errors = sum(
        any("review_error" in attempt for attempt in r.get("attempts", []))
        for r in rows
    )
    return dict(count=len(rows), first=first, passed=passed, minimum=min(scores, default=0), mean=mean,
                errors=sum("error" in r for r in rows), review_errors=review_errors,
                accepted=complete and covered and not any("error" in r for r in rows)
                and review_errors == 0
                and first >= 33 and passed == 36 and min(scores, default=0) >= 85 and mean >= 90,
                results=rows)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--real", action="store_true")
    parser.add_argument("--workers", type=int, choices=range(1, 5), default=1)
    args = parser.parse_args()
    cases = read(ROOT / "benchmarks/frozen-v2.json")
    folder = ROOT / ".runs/frozen-v2"
    folder.mkdir(parents=True, exist_ok=True)
    inputs = [ROOT / "benchmarks/frozen-v2.json", ROOT / "scripts/frozen_trials.py",
              ROOT / "scripts/sample_courses.py", ROOT / "scripts/real_model.py",
              *sorted((ROOT / "src/lore_curriculum").glob("*.py"))]
    fingerprint = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in inputs}
    if (folder / "freeze.json").exists() and read(folder / "freeze.json") != fingerprint:
        raise SystemExit("Frozen inputs changed. Preserve this run and use a new unseen suite.")
    save(folder / "freeze.json", fingerprint)
    def provider(model):
        if args.real:
            return load_provider(ROOT.parent / "lore-desktop/data/local/settings.json", model)
        return {"model": model}
    author, reviewer = provider(MODEL), provider(QWEN)

    def run(pair):
        case, repeat = pair
        dest = folder / case["id"] / str(repeat)
        if (dest / "result.json").exists():
            return read(dest / "result.json")
        if not args.real:
            raise SystemExit("incomplete frozen run, use --real to continue")
        return trial(case, repeat, dest, author, reviewer)

    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        rows = list(pool.map(run, [(case, n) for n in range(1, 4) for case in cases]))
    report = summarize(rows)
    save(folder / "report.json", report)
    print({k: v for k, v in report.items() if k != "results"})
    if not report["accepted"]:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
