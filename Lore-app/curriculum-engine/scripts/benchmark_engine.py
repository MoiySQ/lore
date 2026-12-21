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

from lore_curriculum.evaluation import aggregate, run_case
from lore_curriculum.schemas import Request
from cost_ledger import CostLedger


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


def _real_request(item, provider, max_output_tokens=7000):
    from real_model import generate_json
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
    return generate_json(provider, prompt, max_output_tokens=max_output_tokens)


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
    parser.add_argument("--ledger", type=Path, default=ROOT / ".runs/cost-ledger.json")
    parser.add_argument("--rate-per-million", type=float, default=1.0,
                        help="Conservative USD rate used only for reservation.")
    parser.add_argument("--budget", type=float, default=10.0)
    parser.add_argument("--max-output-tokens", type=int, default=7000)
    parser.add_argument("--resume", action="store_true",
                        help="Reuse completed case IDs from the existing output file.")
    parser.add_argument("--case")
    args = parser.parse_args()
    if args.real and not os.getenv("LORE_REAL_MODEL"):
        parser.error("--real requires LORE_REAL_MODEL to make the model lock explicit")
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
    if args.resume and args.output.exists():
        try:
            previous = json.loads(args.output.read_text(encoding="utf-8"))
            completed_ids = {item["case_id"] for item in previous.get("results", [])}
        except (OSError, ValueError, TypeError):
            completed_ids = set()
    for item in cases:
        if args.case and item["id"] != args.case:
            continue
        if args.resume and item["id"] in completed_ids:
            continue
        request = Request.model_validate(item["request"])
        if provider:
            started = time.perf_counter()
            prompt_size = len(json.dumps(item["request"], ensure_ascii=False))
            estimated_tokens = max(1, prompt_size // 4) + args.max_output_tokens
            reservation = None
            try:
                reservation = ledger.reserve(
                    estimated_tokens / 1_000_000 * args.rate_per_million,
                    f"benchmark:{args.suite}:{item['id']}",
                )
                candidate, meta = _real_request(item, provider, args.max_output_tokens)
                actual = (meta.get("prompt_tokens", 0) + meta.get("completion_tokens", 0)) / 1_000_000 * args.rate_per_million
                ledger.settle(reservation, actual)
                request = Request.model_validate(_preserve_case_constraints(item, candidate))
                calls.append({"case_id": item["id"], "status": "ok", **meta,
                              "reservation_id": reservation, "actual_usd": actual,
                              "seconds": round(time.perf_counter() - started, 3)})
            except Exception as error:
                if reservation:
                    try:
                        if not any(event.get("id") == reservation and event.get("status") == "settled"
                                   for event in ledger._read().get("events", [])):
                            ledger.settle(reservation, 0)
                    except RuntimeError:
                        pass
                failure = {"case_id": item["id"], "status": "failed",
                           "error": str(error)[:300],
                           "seconds": round(time.perf_counter() - started, 3)}
                calls.append(failure)
                model_failures.append(failure)
                continue
        rows.extend(run_case(
            item["id"],
            request,
            args.repeat,
            expected_feasible=item.get("expected_feasible"),
        ))
    output = {"suite": args.suite, "created_at": datetime.now(timezone.utc).isoformat(),
              "real": args.real, "model": args.model if args.real else None,
              "calls": calls, "model_failures": model_failures, **aggregate(rows)}
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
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
