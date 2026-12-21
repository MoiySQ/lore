"""Run the paid Lore course matrix against an OpenAI-compatible relay.

The script discovers models, selects up to five vendor families, then executes
three short and one 30-lesson isolated course per selected model. Results are
JSONL and never contain credentials.
"""
from __future__ import annotations

import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
from urllib.parse import urljoin

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from app.costing import estimate_metrics  # noqa: E402


FAMILY_RULES = (
    ("qwen", ("qwen", "qwq")),
    ("deepseek", ("deepseek",)),
    ("glm", ("glm", "chatglm", "zhipu")),
    ("kimi", ("kimi", "moonshot")),
    ("minimax", ("minimax",)),
    ("gpt", ("gpt", "o1", "o3")),
    ("claude", ("claude",)),
)

# Three short courses deliberately span different generation shapes. Repeating
# the same Python prompt would only measure transport variance and would miss
# cross-course schema and teaching-quality regressions.
SHORT_CASES = ("python", "math", "language")
LONG_CASES = ("long", "long_math", "long_language", "long_design", "long_management")


def select_models(models: list[str], limit: int = 5) -> list[tuple[str, str]]:
    selected: list[tuple[str, str]] = []
    for family, needles in FAMILY_RULES:
        choices = sorted(
            (model for model in models if any(needle in model.casefold() for needle in needles)),
            key=lambda item: (len(item), item.casefold()),
        )
        if choices:
            selected.append((family, choices[0]))
        if len(selected) == limit:
            break
    return selected


async def list_models(base_url: str, api_key: str) -> list[str]:
    url = urljoin(base_url.rstrip("/") + "/", "models")
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.get(url, headers={"Authorization": f"Bearer {api_key}"})
        response.raise_for_status()
        body = response.json()
    return sorted(
        str(row["id"]) for row in body.get("data", [])
        if isinstance(row, dict) and isinstance(row.get("id"), str)
    )


def run_case(base_url: str, model: str, case: str, *, all_lessons: bool, repeat: int, timeout: int,
             api_key_env: str = "LORE_REAL_API_KEY") -> dict:
    result_root = Path(tempfile.mkdtemp(prefix="lore-compiler-"))
    command = [
        sys.executable, str(ROOT / "scripts" / "verify_course_compiler.py"),
        case, "--base-url", base_url, "--model", model,
        "--directory", str(result_root), "--timeout", str(timeout),
        "--api-key-env", api_key_env,
    ]
    print("开始", model, case, result_root.name, flush=True)
    if all_lessons:
        command.append("--all")
    if repeat:
        command.extend(["--repeat"] * repeat)
    began = time.perf_counter()
    try:
        completed = subprocess.run(
            command, capture_output=True, text=True, encoding="utf-8", errors="replace",
            env={**os.environ, "PYTHONUTF8": "1"}, timeout=timeout * (repeat + 1) + 60,
        )
        stdout, stderr = completed.stdout, completed.stderr
        returncode = completed.returncode
    except subprocess.TimeoutExpired as exc:
        stdout = exc.stdout or ""
        stderr = exc.stderr or ""
        if isinstance(stdout, bytes):
            stdout = stdout.decode("utf-8", "replace")
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", "replace")
        elapsed = time.perf_counter() - began
        payload = {
            "case": case,
            "model": model,
            "workspace_id": result_root.name,
            "status": "timeout",
            "returncode": None,
            "reason": "子进程超时",
            "seconds_wall": round(elapsed, 2),
        }
        return payload
    elapsed = time.perf_counter() - began
    lines = [line for line in stdout.splitlines() if line.strip()]
    payload: dict = {"returncode": returncode}
    for line in reversed(lines):
        try:
            value = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(value, dict) and "metrics" in value:
            payload.update(value)
            break
    payload.update({
        "case": case,
        "model": model,
        "workspace_id": result_root.name,
        "seconds_wall": round(elapsed, 2),
    })
    if returncode != 0:
        payload.setdefault("status", "failed")
        payload.setdefault("reason", (stderr.splitlines() or ["未知错误"])[-1].split(":")[0][:60])
        key = os.environ.get(api_key_env)
        if key:
            payload["reason"] = payload["reason"].replace(key, "[redacted]")
    elif "status" not in payload:
        payload["status"] = "success"
    return payload


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-url", default=os.getenv("LORE_REAL_BASE_URL", ""))
    parser.add_argument("--api-key-env", default="LORE_REAL_API_KEY")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=5)
    parser.add_argument("--timeout", type=int, default=1800)
    parser.add_argument("--long-timeout", type=int, default=5400)
    parser.add_argument("--workers", type=int, choices=range(1, 11), default=5)
    parser.add_argument(
        "--retry-failed",
        action="store_true",
        help="保留已通过记录，仅重新执行失败或超时的矩阵格子",
    )
    parser.add_argument("--models", nargs="+")
    args = parser.parse_args()
    key = os.getenv(args.api_key_env, "").strip()
    if not args.base_url or not key:
        raise SystemExit("请设置 LORE_REAL_BASE_URL 和 LORE_REAL_API_KEY")
    models = asyncio.run(list_models(args.base_url, key))
    selected = select_models(args.models or models, args.limit)
    if args.models and set(args.models) - set(models):
        raise SystemExit("请求的测试模型未完整出现在接口清单中")
    if len(selected) < args.limit:
        raise SystemExit(f"接口中只找到 {len(selected)} 个不同厂商族模型，无法完成 {args.limit} 家测试")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    completed: set[tuple[str, str, int]] = set()
    successful: set[tuple[str, str, int]] = set()
    if args.output.exists():
        for line in args.output.read_text(encoding="utf-8").splitlines():
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                continue
            if row.get("family") and row.get("case") and row.get("iteration"):
                key = (row["model"], row["case"], int(row["iteration"]))
                completed.add(key)
                if row.get("status") in {"success", "approved", "ready"} and row.get("returncode") == 0:
                    successful.add(key)
    with args.output.open("a", encoding="utf-8") as stream:
        if not completed:
            stream.write(json.dumps({"kind": "selection", "models": selected}, ensure_ascii=False) + "\n")
            stream.flush()
        with ThreadPoolExecutor(args.workers) as pool:
            pending = {}
            for iteration in (0, 1, 2, 3):
                for index, (family, model) in enumerate(selected):
                    case = SHORT_CASES[iteration - 1] if iteration else LONG_CASES[index % len(LONG_CASES)]
                    key = (model, case, iteration or 1)
                    if key in successful or (key in completed and not args.retry_failed):
                        continue
                    future = pool.submit(run_case, args.base_url, model, case, all_lessons=True, repeat=0,
                                         timeout=args.timeout if iteration else args.long_timeout,
                                         api_key_env=args.api_key_env)
                    pending[future] = family, model, case, iteration
            for future in as_completed(pending):
                family, model, case, iteration = pending[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = dict(model=model, case=case, status="failed", reason=type(exc).__name__, returncode=1)
                row.update(family=family, iteration=iteration or 1, length="short" if iteration else "30_lessons")
                if isinstance(metrics := row.get("metrics"), dict):
                    row["cost"] = estimate_metrics(metrics, model)
                stream.write(json.dumps(row, ensure_ascii=False) + "\n")
                stream.flush()
                print("完成", model, case, row["status"], row.get("seconds_wall"), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
