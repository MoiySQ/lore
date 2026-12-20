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
    "long": "用25课完成 Python 离线日志分析工具箱。Windows PowerShell，已安装 Python 3，会变量、循环和函数。用标准库完成单文件读取、目录批处理、坏行处理、级别筛选、CSV 导出、命令行参数、自动化测试，在陌生目录验收。",
    "csv": "用 3 课学习 CSV 数据清洗和报告生成。会 Python 循环和函数，只用标准库，处理缺失值、重复行、无效数字并统计，最终验证陌生输入的数据报告。",
    "math": "用 3 课学习一元二次函数的图像变化。已会基本代数，掌握顶点、平移、开口方向，用陌生参数计算并解释图像。",
    "network": "用 3 课学习网络基础实验。使用浏览器开发者工具，在自己控制的本地页面辨别请求方法、响应状态和延迟，完成一份可复核的诊断记录。",
    "language": "用 3 课学习英语技术文档阅读与摘要。已有基础英语，能读短句，识别术语、操作约束和事实依据，最终给出陌生文档的准确中文摘要。",
    "design": "用 3 课学习界面设计规范，已有基础绘图技能，掌握信息层级、组件一致性和可访问性，最终提交陌生场景的可评审界面草图。",
    "management": "用 3 课学习项目管理与交付计划，零基础，掌握任务分解、依赖、风险和验收证据，最终为陌生项目提交可检查计划。",
}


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
    parser.add_argument("--probe-only", action="store_true", help="Only verify the selected real model")
    parser.add_argument("--timeout", type=int, default=3600, help="Seconds per job")
    parser.add_argument("--resume", type=UUID, help="Retry a failed job in its original isolated directory")
    args = parser.parse_args()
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
    if args.provider:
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
    print(root, provider["base_url"], model_name, flush=True)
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
            deadline = time.monotonic() + args.timeout
            while True:
                job = client.get(url).raise_for_status().json()
                metrics = job.get("metrics") or {}
                if time.monotonic() > deadline and job["status"] not in {"failed", "cancelled", "ready"}:
                    client.post(url+"/cancel").raise_for_status()
                    raise TimeoutError(f"Job {url} timed out. Resume in {root}")
                if last != job["stage"]:
                    last = job["stage"]
                    print(last, {k: metrics.get(k) for k in ("requests", "hits", "revisions", "seconds")}, flush=True)
                if job["status"] in {"failed", "cancelled", "ready"}:
                    print(json.dumps(dict(case=args.case, job=url, status=job["status"], model=model_name,
                        estimated_requests=sum(bool(c.get("estimated")) for c in metrics.get("calls", [])),
                        metrics={k:v for k,v in metrics.items() if isinstance(v, (float,int))})), flush=True)
                    if not job["ready"]:
                        raise RuntimeError(job["error"])
                    course = job["course"]
                    assert len(course["outline"]) == (25 if args.case == "long" else 3)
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
                        if checkpoint:
                            item = checkpoint[0]
                            response = client.put(path+"/practice-submission", json=dict(
                                question=item["id"], version=version, expected_revision=0,
                                value="已完成验收，逐项核对交付证据。", operation=str(uuid4()),
                            )).raise_for_status().json()
                            assert response["result"]["reference"]["criteria"]
                        print("已验证阅读、三题即时反馈、验收入口", row["id"], flush=True)
                    break
                time.sleep(1)


if __name__ == "__main__":
    main()
