from __future__ import annotations

import argparse
import json
import os
import time
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from lore_curriculum.evaluation import aggregate, run_case, failed_case
from lore_curriculum.schemas import Request
from cost_ledger import CostLedger
from real_model import LEDGER, paid_json


REQUEST_SCHEMA_HINT = """
Request 必须严格使用字段 goal、learner、lessons、minutes、session_minutes、research、
assessment、capabilities、terms、environments。capability 使用 id、title、requires、
terminology、uses、creates、environment、needs、minutes、demo、practice、evidence、
recover、milestone、recall、why。term 使用 id、title、requires、at、meaning、purpose、
example、misconception、aliases、original、later。不要输出 term、name、definition
等替代字段，不要虚构文件或环境。
"""


def _real_candidate(item, provider, ledger, *, instruction: str, max_output_tokens: int) -> tuple[Request, dict]:
    prompt = (
        f"{instruction}\n"
        "只输出 JSON 对象，字段必须是 request，request 必须符合 Lore Curriculum Engine Request。"
        "所有能力 requires 只能引用已声明能力 ID，术语首次使用前必须有 meaning 与 purpose。"
        "如果 capability.uses 引用了产物，必须由更早 capability.creates 用相同 ID 产生。"
        "不能把 capability ID 当作 artifact，除非前置 capability 明确 creates 该 ID。"
        "每个 capability.terminology 项都必须有 terms 中同 ID 的定义。"
        f"{REQUEST_SCHEMA_HINT}"
        f"\n案例：{json.dumps(item['request'], ensure_ascii=False)}"
    )
    candidate, meta = paid_json(provider, prompt, ledger, f"tune:{item['id']}", max_output_tokens)
    return Request.model_validate(candidate.get("request", candidate)), meta


def main():
    parser = argparse.ArgumentParser(description="Compare LCE parameter candidates on a local fixture suite.")
    parser.add_argument("--cases", type=Path, default=ROOT / "benchmarks/cases.json")
    parser.add_argument("--compare", action="store_true")
    parser.add_argument("--real", action="store_true")
    parser.add_argument("--settings", type=Path,
                        default=ROOT.parent / "lore-desktop/data/local/settings.json")
    parser.add_argument("--model", default="deepseek-v4.1-flash-1214")
    parser.add_argument("--ledger", type=Path, default=LEDGER)
    parser.add_argument("--budget", type=float, default=10.0)
    parser.add_argument("--max-output-tokens", type=int, default=7000)
    parser.add_argument("--output", type=Path, default=ROOT / ".runs/tuning.json")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    provider = None
    ledger = CostLedger(args.ledger, args.budget)
    if args.real:
        if os.getenv("LORE_REAL_MODEL") != args.model:
            parser.error("LORE_REAL_MODEL must match --model")
        from real_model import load_provider
        provider = load_provider(args.settings, args.model)
    results = []
    calls = []
    model_failures = []
    variants = (
        "从最终验收任务反向分解必要能力，并优先保证可执行性。",
        "先列出验收证据，再递归补齐前置能力，裁剪无关内容。",
    )
    for item in cases:
        if item.get("suite", "development") != "development":
            continue
        request = Request.model_validate(item["request"])
        if provider:
            selected = []
            for variant in variants:
                try:
                    candidate, meta = _real_candidate(
                        item, provider, ledger, instruction=variant,
                        max_output_tokens=args.max_output_tokens,
                    )
                    selected.append(candidate)
                    calls.append({"case_id": item["id"], "variant": variant, "status": "ok",
                                  **meta})
                except Exception as error:
                    failure = {"case_id": item["id"], "variant": variant,
                               "status": "failed", "error": str(error)[:300]}
                    calls.append(failure)
                    model_failures.append(failure)
            if selected:
                # Compare both variants deterministically and keep the one with
                # the stronger repaired report. The call itself is never used
                # to bypass the engine's structural checks.
                candidates = [(candidate, aggregate(run_case(
                    item["id"], candidate, 1, expected_feasible=item.get("expected_feasible")
                ))) for candidate in selected]
                request = max(candidates, key=lambda row: (
                    row[1]["correct"], row[1]["average_score"]
                ))[0]
            else:
                results.append(failed_case(item["id"], 1, item.get("expected_feasible"), "all model variants failed"))
                continue
        results.extend(run_case(
            item["id"], request, 1, expected_feasible=item.get("expected_feasible")
        ))
    output = {
        "compare": args.compare,
        "real": args.real,
        "calls": calls,
        "model_failures": model_failures,
        "aggregate": aggregate(results),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(output, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(output["aggregate"], ensure_ascii=False))
    if model_failures:
        raise SystemExit(2)


if __name__ == "__main__":
    main()
