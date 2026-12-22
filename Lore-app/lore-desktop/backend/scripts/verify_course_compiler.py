"""Opt-in paid desktop API smoke test. Never imported by the fixture suite."""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import os
from pathlib import Path
import sys
import tempfile
import time
from uuid import UUID, uuid4

from fastapi.testclient import TestClient

MODEL = os.getenv("LORE_REAL_MODEL", "").strip()
GOALS = {
    "python": "用 3 课完成 Python 离线日志分析工具。Windows PowerShell，已安装 Python 3，会变量、循环、函数和读写文本。只用标准库，统计各级别数量，跳过并记录坏行数，最后用陌生文件验证。",
    "web": "用 3 课学会用 HTML 和 CSS 做静态个人主页。Windows，有浏览器和编辑器，零基础。要有语义化的个人介绍、项目列表和手机布局，最后用一份陌生简历验收。",
    "long": "用30课完成 Python 离线日志分析工具箱。Windows PowerShell，已安装 Python 3，会变量、循环和函数。用标准库完成单文件读取、目录批处理、坏行处理、级别筛选、CSV 导出、命令行参数、自动化测试，在陌生目录验收。",
    "long_math": "用30课学习初中函数建模。会四则运算、方程和坐标。用纸笔从表格、一次函数、二次函数、读图、参数变化进阶到建模、比较方案和检验误差。最终给陌生情境提交可复核的决策报告。",
    "long_language": "用30课学习英文技术文档阅读与写作，能读简单英语句子。用纯文本练习，从术语、条件句、步骤、限制、异常处理到核实引文与双语改写。最后独立将一份陌生英文说明改写为可执行的中文指南。",
    "long_design": "用30课学习信息设计，零基础，用纸笔和普通文本编辑器。完成需求梳理、信息层级、对齐与留白、颜色与对比、组件一致性、可用性测试和修订，最后为陌生社区活动交付可评审的报名流程原型。",
    "long_management": "用30课学习小型项目管理，零基础，用纸笔和普通表格完成社区活动筹备。学习需求澄清、工作拆分、前置依赖、排期、预算、风险、变更和验收。最后独立为陌生项目提交可复核的交付计划。",
    "medium": "用20课完成 Python 命令行读书笔记管理工具。Windows PowerShell，已安装 Python 3，会变量、循环、函数与文件读写，没有命令行项目经验。只用标准库实现笔记新增、列表、搜索、标签筛选、JSON 持久化、坏数据容错与自动化测试，最后在陌生笔记库验收。",
    "csv": "用 3 课学习 CSV 数据清洗和报告生成。会 Python 循环和函数，只用标准库，处理缺失值、重复行、无效数字并统计，最终验证陌生输入的数据报告。",
    "math": "用 3 课学习一元二次函数的图像变化。已会基本代数，掌握顶点、平移、开口方向，用陌生参数计算并解释图像。",
    "network": "用 3 课学习网络基础实验。使用浏览器开发者工具，在自己控制的本地页面辨别请求方法、响应状态和延迟，完成一份可复核的诊断记录。",
    "language": "用 3 课学习英语技术文档阅读与摘要。已有基础英语，能读短句，识别术语、操作约束和事实依据，最终给出陌生文档的准确中文摘要。",
    "design": "用 3 课学习界面设计规范，已有基础绘图技能，掌握信息层级、组件一致性和可访问性，最终提交陌生场景的可评审界面草图。",
    "management": "用 3 课学习项目管理与交付计划，零基础，掌握任务分解、依赖、风险和验收证据，最终为陌生项目提交可检查计划。",
}
EXPECTED_LESSONS = {name: 30 for name in GOALS if name.startswith("long")}
EXPECTED_LESSONS["medium"] = 20


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("case", choices=GOALS)
    parser.add_argument("--all", action="store_true")
    parser.add_argument("--repeat", action="store_true")
    parser.add_argument("--web-search", action="store_true")
    parser.add_argument("--directory", type=Path)
    parser.add_argument("--settings", type=Path, help="Read only the selected desktop provider")
    parser.add_argument("--provider", help="Explicit provider ID; never fall back to the active relay")
    parser.add_argument("--model", help="Explicit model ID for this validation")
    parser.add_argument("--base-url", help="OpenAI-compatible base URL for an isolated provider")
    parser.add_argument("--api-key-env", default="LORE_REAL_API_KEY",
                        help="Environment variable containing the API key")
    parser.add_argument("--probe-only", action="store_true", help="Only verify the selected real model")
    parser.add_argument("--timeout", type=int, default=None,
                        help="Seconds per job (default scales with the expected lesson count)")
    parser.add_argument("--json-report", type=Path, help="Write the final verification report as JSON")
    parser.add_argument("--resume", type=UUID, help="Retry a failed job in its original isolated directory")
    args = parser.parse_args()
    expected_lessons = EXPECTED_LESSONS.get(args.case, 3)
    is_long = expected_lessons > 3
    timeout = args.timeout or max(1800, 900 + expected_lessons * 420)
    if args.resume and not args.directory:
        parser.error("--resume requires --directory")
    root = (args.directory or Path(tempfile.mkdtemp(prefix="lore-compiler-"))).resolve()
    if root.parent != Path(tempfile.gettempdir()).resolve() or not root.name.startswith("lore-compiler-"):
        raise ValueError("Use an isolated temporary compiler directory")
    backend = Path(__file__).resolve().parents[1]
    sys.path.insert(0, str(backend))
    os.environ.update(LORE_DATA_DIR=str(root), LORE_COURSE_TRACE="1", LORE_CONFIG=str(root/"config.yaml"))
    os.environ.pop("LORE_E2E_FIXTURE", None)
    from app import config, llm
    from app.scope import account_id
    from app.desktop_app import app, DESKTOP_TOKEN
    token = account_id.set("local")
    desktop = Path(os.environ.get("LOCALAPPDATA", "")) / "Lore/local/settings.json"
    source = args.settings or (desktop if desktop.is_file() else backend.parent/"data/local/settings.json")
    if args.base_url:
        requested_model = args.model or MODEL
        if not requested_model:
            raise RuntimeError("--base-url requires --model")
        original = {
            "providers": [{
                "id": "benchmark-relay",
                "name": "Benchmark relay",
                "kind": "custom",
                "base_url": args.base_url,
                "api_format": "openai_chat",
                "api_key": os.getenv(args.api_key_env, ""),
                "models": [{"name": requested_model, "enabled": True}],
                "enabled": True,
            }],
            "active": {"provider_id": "benchmark-relay", "model": requested_model},
        }
    else:
        original = json.loads(source.read_text(encoding="utf-8-sig"))
    active = original.get("active") or {}
    provider_id = args.provider or active.get("provider_id")
    selected = next((copy.deepcopy(p) for p in original["providers"] if p["id"] == provider_id), None)
    if selected is None:
        raise RuntimeError(f"Provider {provider_id!r} was not found")
    requested_model = args.model or MODEL or (
        str(active.get("model") or "") if provider_id == active.get("provider_id")
        else next((m["name"] for m in selected["models"] if m["enabled"]), "")
    )
    if not requested_model:
        raise RuntimeError("Specify a model with --model or LORE_REAL_MODEL")
    if args.base_url:
        selected["api_key"] = os.getenv(args.api_key_env, "").strip()
    elif args.provider:
        selected["enabled"] = True
        if not any(m["name"] == requested_model and m["enabled"] for m in selected["models"]):
            selected["models"] = [{"name": requested_model, "enabled": True}]
    elif not selected["enabled"] or not any(
        m["name"] == requested_model and m["enabled"] for m in selected["models"]
    ):
        raise RuntimeError("No enabled provider contains the active model")
    model_name = requested_model
    settings = config.default_settings()
    settings.update(providers=[selected], active={"provider_id": selected["id"], "model": model_name,
                    "reasoning_variant": active.get("reasoning_variant") if model_name == active.get("model") else None},
                    ai_setup_completed=True)
    config._load_provider_keys(settings)
    if provider_id == "siliconflow" and args.provider:
        key = os.getenv("SILICONFLOW_API_KEY", "").strip()
        if key:
            selected["api_key"] = key
    config.load_settings = lambda: copy.deepcopy(settings)
    provider = config.get_active_provider()
    if not provider or not provider.get("api_key") or provider["model"] != model_name or llm.is_fixture_mode():
        raise RuntimeError(f"Provider {provider_id!r} must have an accessible real credential")
    account_id.reset(token)
    print(root.name, model_name, flush=True)
    if args.probe_only:
        from app import model_runtime
        result = asyncio.run(model_runtime.probe_model(provider, llm.chat_once, force=True))
        print(json.dumps(result, ensure_ascii=False), flush=True)
        if not result.get("ok"):
            raise RuntimeError("Real model probe failed")
        return
    with TestClient(app, headers={"x-lore-desktop": DESKTOP_TOKEN}) as client:
        client.get("/api/health").raise_for_status()
        body = dict(goal=GOALS[args.case], web_search=args.web_search, all_lessons=args.all, model=settings["active"])
        for iteration in range(1 + int(args.repeat)):
            resume = args.resume if not iteration else None
            url = f"/api/course-jobs/{resume or uuid4()}"
            print(url, flush=True)
            if resume:
                previous = client.get(url).raise_for_status().json()
                if previous["goal"] != body["goal"] or previous["all_lessons"] != args.all:
                    raise ValueError("The saved goal or course scope differs from the requested case")
                if previous["status"] in {"failed", "cancelled"}:
                    client.post(url+"/retry").raise_for_status()
            else:
                client.put(url, json=body).raise_for_status()
            last = ""
            deadline = time.monotonic() + timeout
            while True:
                job = client.get(url).raise_for_status().json()
                metrics = job.get("metrics") or {}
                def snapshot(status):
                    return dict(case=args.case, job=url, status=status, model=model_name,
                                stage=job.get("stage", "")[:120], completed_lessons=job.get("completed_lessons", 0),
                                estimated_requests=sum(bool(c.get("estimated")) for c in metrics.get("calls", [])),
                                metrics={k:v for k,v in metrics.items() if isinstance(v, (float,int))})
                if time.monotonic() > deadline and job["status"] not in {"failed", "cancelled", "ready"}:
                    client.post(url+"/cancel").raise_for_status()
                    summary = snapshot("timeout")
                    print(json.dumps(summary), flush=True)
                    if args.json_report:
                        args.json_report.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
                    raise TimeoutError(f"Job {url} timed out. Resume in {root}")
                if last != job["stage"]:
                    last = job["stage"]
                    print(last, {k: metrics.get(k) for k in ("requests", "hits", "revisions", "seconds")}, flush=True)
                if job["status"] in {"failed", "cancelled", "ready"}:
                    if not job["ready"]:
                        summary = {**snapshot(job["status"]), "reason": str(job["error"])[:320],
                                   "lesson_quality": [item for item in (job.get("lesson_quality") or [])
                                                      if isinstance(item, dict)][-8:]}
                        print(json.dumps(summary, ensure_ascii=False), flush=True)
                        if args.json_report:
                            args.json_report.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
                        raise RuntimeError(job["error"])
                    print(json.dumps(snapshot("verifying")), flush=True)
                    course = job["course"]
                    assert len(course["outline"]) == expected_lessons
                    coherence = client.get(
                        f"/api/courses/{course['target']['slug']}",
                        params={"workspace": None},
                    ).raise_for_status().json().get("coherence") or {}
                    if is_long:
                        assert coherence.get("lesson_count") == expected_lessons
                        assert isinstance(coherence.get("score"), (int, float))
                        assert coherence.get("coverage", {}).get("checkpoints", 0) >= 1
                    quality = {
                        "lesson_count": len(course["outline"]),
                        "checked_lessons": 0,
                        "exercise_count": 0,
                        "checkpoint_count": 0,
                        "coherence_score": coherence.get("score"),
                        "coherence_warnings": len(coherence.get("warnings") or []),
                        "coverage": coherence.get("coverage") or {},
                    }
                    report = client.get(f"/api/quality/courses/{course['target']['slug']}").raise_for_status().json()
                    quality["evaluation"] = report["quality"]
                    for row in course["outline"][:None if args.all else 1]:
                        path = f"/api/courses/{course['target']['slug']}/nodes/{row['id']}"
                        reading = client.get(path+"/reading").raise_for_status().json()
                        assert len(reading["exercises"]) == 3 and "#lesson-section-2" in reading["markdown"]
                        assert client.get(path+"/materials").raise_for_status().json()["readable"]
                        practice = client.get(path+"/practice-state").raise_for_status().json()
                        version = practice["version"]
                        for exercise in reading["exercises"]:
                            if "opts" in exercise:
                                correct = str(exercise["ans"])
                                wrong = str((exercise["ans"] + 1) % len(exercise["opts"]))
                            else:
                                correct = exercise["expected_output"]
                                wrong = correct + "（错误结果）"
                            for value, expected in ((wrong, False), (correct, True)):
                                result = client.put(path+"/inline-submission", json=dict(
                                    question=exercise["id"], version=version, expected_revision=0,
                                    value=value, operation=str(uuid4()),
                                )).raise_for_status().json()
                                assert result["feedback"]["correct"] is expected
                        checkpoint = [item for item in practice["items"] if item.get("checkpoint")]
                        assert bool(checkpoint) == bool(row["checkpoint"])
                        quality["checked_lessons"] += 1
                        quality["exercise_count"] += len(reading["exercises"])
                        quality["checkpoint_count"] += len(checkpoint)
                        if checkpoint:
                            item = checkpoint[0]
                            # A resumed verification can encounter a checkpoint that was
                            # already submitted by the previous verification attempt. The
                            # practice API deliberately returns a conflict object in that
                            # case, so inspect the current state before submitting again.
                            current_result = (practice.get("results") or {}).get(item["id"])
                            if not current_result or not (current_result.get("reference") or {}).get("criteria"):
                                expected_revision = (practice.get("drafts") or {}).get(
                                    item["id"], {"revision": 0}
                                ).get("revision", 0)
                                response = client.put(path+"/practice-submission", json=dict(
                                    question=item["id"], version=version,
                                    expected_revision=expected_revision,
                                    value="已完成验收，逐项核对交付证据。", operation=str(uuid4()),
                                )).raise_for_status().json()
                                if response.get("conflict"):
                                    refreshed = client.get(path+"/practice-state").raise_for_status().json()
                                    current_result = (refreshed.get("results") or {}).get(item["id"])
                                else:
                                    current_result = response.get("result")
                            assert current_result and (current_result.get("reference") or {}).get("criteria")
                    print("已验证阅读、三题即时反馈、验收入口", row["id"], flush=True)
                    print(json.dumps(dict(
                        case=args.case, job=url, status=job["status"], model=model_name,
                        estimated_requests=sum(bool(c.get("estimated")) for c in metrics.get("calls", [])),
                        metrics={k:v for k,v in metrics.items() if isinstance(v, (float,int))},
                        quality=quality,
                        coherence=coherence if is_long else None,
                    ), ensure_ascii=False), flush=True)
                    if args.json_report:
                        args.json_report.write_text(json.dumps(dict(
                            case=args.case, job=url, status=job["status"], model=model_name,
                            elapsed_seconds=metrics.get("seconds"),
                            metrics={k: v for k, v in metrics.items() if isinstance(v, (float, int))},
                            quality=quality,
                            coherence=coherence if is_long else None,
                        ), ensure_ascii=False, indent=2), encoding="utf-8")
                    if is_long:
                        print(json.dumps({
                            "coherence_score": coherence.get("score"),
                            "coherence_warnings": len(coherence.get("warnings") or []),
                            "coverage": coherence.get("coverage"),
                        }, ensure_ascii=False), flush=True)
                    break
                time.sleep(1)


if __name__ == "__main__":
    main()
