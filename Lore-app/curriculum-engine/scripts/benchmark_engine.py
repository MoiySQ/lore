from __future__ import annotations

import argparse
from copy import deepcopy
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from dataclasses import replace
from lore_curriculum.evaluation import aggregate, run_case, failed_case, CaseResult
from lore_curriculum.schemas import Request, ValidationReport
from cost_ledger import CostLedger
from real_model import LEDGER, paid_json


REQUEST_SCHEMA_HINT = """
输出对象必须严格符合下面的字段结构，不要使用其他字段名，也不要把术语写成
{"term": "..."} 这种格式：
{
  "goal": "最终学习目标",
  "learner": {
    "skills": {"能力ID": "unknown|reported|explained|assisted|independent|transfer"},
    "background": "", "resources": [], "unavailable": [], "retention_days": 14
  },
  "lessons": null, "minutes": null, "session_minutes": 45, "research": [],
  "assessment": {
    "task": "可执行验收任务", "evidence": "可观察证据",
    "failure": "失败条件", "targets": ["能力ID"]
  },
  "capabilities": [{
    "id": "stable-id", "title": "能力名称", "requires": [],
    "alternatives": [], "terminology": [], "uses": [], "creates": [],
    "environment": null, "needs": [], "minutes": 30, "demo": "完整示范",
    "practice": "练习任务", "evidence": "掌握证据", "recover": "失败恢复",
    "milestone": "", "recall": "", "why": "为什么需要"
  }],
  "terms": [{
    "id": "term-id", "title": "术语", "requires": [], "at": "能力ID",
    "meaning": "初学者解释", "purpose": "实际用途", "example": "课程例子",
    "misconception": "常见误解", "aliases": [], "original": "", "later": []
  }],
  "environments": [{
    "id": "env-id", "at": "能力ID", "purpose": "用途", "owner": "课程",
    "directory": "真实目录", "setup": "准备步骤", "run": "运行步骤",
    "verify": "预期结果", "cleanup": "清理步骤", "recover": "恢复步骤",
    "status": "unverified"
  }]
}
"""


def _real_request(item, provider, ledger, label, max_output_tokens=7000):
    prompt = (
        "根据下面的学习目标和学习者资料，独立生成一个 Lore Curriculum Engine Request。"
        "必须输出一个 JSON 对象，字段严格包括 goal、learner、assessment、capabilities、terms、environments。"
        "capabilities 必须从最终验收倒推，requires 只能引用存在的能力 ID，所有术语首次使用前必须有 meaning 和 purpose。"
        "如果 capability 的 uses 写了某个产物，那么更早的 capability.creates 必须用完全相同的产物 ID 产生它。"
        "不能把 capability ID 自动当作 artifact，除非前置 capability 明确 creates 该 ID。"
        "每个 terminology 中出现的术语都必须在 terms 中定义，terms.id 必须与 terminology 字符串完全一致。"
        "不要虚构已存在的项目、文件、环境或操作结果。"
        f"\n字段模板：{REQUEST_SCHEMA_HINT}"
        f"\n原始案例：{json.dumps(item['request'], ensure_ascii=False)}"
    )
    return paid_json(provider, prompt, ledger, label, max_output_tokens)


def _preserve_case_constraints(item: dict, candidate: dict) -> dict:
    """Keep user-supplied constraints authoritative after model enrichment.

    Holdout cases deliberately contain impossible conditions. The model may
    fill optional teaching text, but it must not remove a prerequisite, add a
    missing environment, relax a time limit, or invent a replacement
    capability graph to make an impossible case appear feasible.
    """
    original = deepcopy(item["request"])
    if item.get("expected_feasible") is not False:
        return candidate
    result = deepcopy(original)
    generated = candidate.get("request", candidate)
    for key in ("goal", "learner", "lessons", "minutes", "session_minutes", "research", "assessment"):
        if key in original:
            result[key] = deepcopy(original[key])
    original_caps = {row["id"]: row for row in original.get("capabilities", [])}
    generated_caps = {row.get("id"): row for row in generated.get("capabilities", [])
                      if isinstance(row, dict) and row.get("id")}
    if set(generated_caps) != set(original_caps):
        raise ValueError("model changed the holdout capability ID set")
    merged_caps = []
    for capability_id, original_cap in original_caps.items():
        row = deepcopy(original_cap)
        generated_cap = generated_caps[capability_id]
        for key, value in generated_cap.items():
            if key not in original_cap:
                row[key] = deepcopy(value)
        merged_caps.append(row)
    result["capabilities"] = merged_caps
    for collection in ("terms", "environments"):
        result[collection] = deepcopy(original.get(collection, []))
    return result


def main():
    parser = argparse.ArgumentParser(description="Run deterministic or opt-in real LCE benchmarks.")
    parser.add_argument("--suite", choices=["development", "holdout"], default="development")
    parser.add_argument("--cases", type=Path, default=ROOT / "benchmarks/cases.json")
    parser.add_argument("--output", type=Path, default=ROOT / ".runs/benchmark.json")
    parser.add_argument("--repeat", type=int, default=1, choices=range(1, 4))
    parser.add_argument("--real", action="store_true", help="Reserved for the injected LLM evaluator.")
    parser.add_argument("--settings", type=Path,
                        default=ROOT.parent / "lore-desktop/data/local/settings.json")
    parser.add_argument("--model", default="deepseek-v4.1-flash-1214")
    parser.add_argument("--ledger", type=Path, default=LEDGER)
    parser.add_argument("--budget", type=float, default=10.0)
    parser.add_argument("--max-output-tokens", type=int, default=7000)
    parser.add_argument("--resume", action="store_true",
                        help="Reuse completed case IDs from the existing output file.")
    parser.add_argument("--case")
    args = parser.parse_args()
    if args.real and os.getenv("LORE_REAL_MODEL") != args.model:
        parser.error("LORE_REAL_MODEL must match --model")
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    if args.suite in {"development", "holdout"}:
        selected = [item for item in cases if item.get("suite", "development") == args.suite]
        if selected:
            cases = selected
    provider = None
    ledger = CostLedger(args.ledger, args.budget)
    if args.real:
        from real_model import load_provider
        provider = load_provider(args.settings, args.model)
    rows = []
    calls = []
    model_failures = []
    completed_ids = set()
    signature = dict(suite=args.suite, real=args.real, model=args.model if args.real else None,
                     cases=str(args.cases.resolve()), repeat=args.repeat, case=args.case, format=2)
    if args.resume and args.output.exists():
        previous = json.loads(args.output.read_text(encoding="utf-8"))
        if previous.get("configuration") != signature:
            parser.error("resume configuration mismatch")
        for row in previous["results"]:
            rows.append(CaseResult(row["case_id"], row["repeat"],
                                   ValidationReport.model_validate(row["first_report"]),
                                   ValidationReport.model_validate(row["repaired_report"]),
                                   row["expected_feasible"], row["error"]))
            completed_ids.add((row["case_id"], row["repeat"]))
        calls = previous["calls"]
        model_failures = previous["model_failures"]

    def checkpoint():
        output = {"suite": args.suite, "created_at": datetime.now(timezone.utc).isoformat(),
                  "configuration": signature, "real": args.real, "model": signature["model"],
                  "calls": calls, "model_failures": model_failures, **aggregate(rows)}
        args.output.parent.mkdir(parents=True, exist_ok=True)
        temp = args.output.with_suffix(".tmp")
        temp.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        temp.replace(args.output)
        return output
    for item in cases:
        if args.case and item["id"] != args.case:
            continue
        for repeat in range(1, args.repeat + 1):
            if (item["id"], repeat) in completed_ids:
                continue
            request = Request.model_validate(item["request"])
            try:
                if provider:
                    candidate, meta = _real_request(item, provider, ledger,
                        f"benchmark:{args.suite}:{item['id']}:{repeat}", args.max_output_tokens)
                    request = Request.model_validate(_preserve_case_constraints(item, candidate))
                    calls.append({"case_id": item["id"], "repeat": repeat, "status": "ok", **meta,
                                  "candidate": candidate})
                result = run_case(item["id"], request, 1, expected_feasible=item.get("expected_feasible"))[0]
                rows.append(replace(result, repeat=repeat))
            except Exception as error:
                failure = {"case_id": item["id"], "repeat": repeat, "status": "failed", "error": str(error)[:300]}
                calls.append(failure)
                model_failures.append(failure)
                rows.append(failed_case(item["id"], repeat, item.get("expected_feasible"), failure["error"]))
            checkpoint()
    output = checkpoint()
    print(json.dumps({key: output[key] for key in (
        "suite", "cases", "first_pass", "repaired_pass", "correct", "accuracy",
        "feasible_cases", "feasible_repaired_pass", "feasible_pass_rate",
        "infeasible_cases", "infeasible_correct", "infeasible_accuracy",
        "minimum_score", "average_score",
    )}, ensure_ascii=False))
    if model_failures:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
