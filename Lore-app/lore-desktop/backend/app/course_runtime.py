"""Scoped proposal cache, single flight and metering for the course compiler."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from contextlib import closing
from contextvars import ContextVar
from functools import lru_cache
import logging
import json
import re
from pathlib import Path
import sqlite3
import time

from fastapi import HTTPException
from openai import APIConnectionError, APIError
from pydantic import ValidationError

from . import config, costing, course_model_router, errors, llm, model_calling, model_runtime, prompts
from .course_facts import (
    MilestonePlan, VERSION, canonical, coerce_activities_payload, coerce_plan_payload,
    coerce_section_payload, coerce_review_payload, digest,
)
from .scope import scoped

_hot = OrderedDict()
_pending = {}
logger = logging.getLogger(__name__)
current: ContextVar[Run | None] = ContextVar("course_run", default=None)
# 推理模型的隐藏思考 token 与正文共用 completion 计数，单课 4–5 次调用
# 各按 24k 输出上限计算需要约 12 万预算；预算只作异常熔断，不应误伤正常慢课。
LIMITS = dict(requests=18, prompt_tokens=160000, completion_tokens=120000, seconds=900)


class ProposalRejected(HTTPException):
    """Only a rejected proposal may trigger a narrower review."""

    def __init__(self, role, detail):
        super().__init__(502, f"{role} 对象未通过检查，已保留其他结果。{detail[:280]}")


EMPTY_REPLY_HINT = (
    "模型返回空回复（可能开启了推理模式或输出预算被推理耗尽）。"
    "请在模型选择中关闭深度思考或降低推理强度，也可以切换模型后继续；已通过的内容会保留。"
)
TRUNCATED_REPLY_HINT = (
    "输出达到上限被截断。"
    "已在后续尝试中放宽输出预算；若仍然不足，请压缩字段说明并优先保证完整 JSON。"
)


@lru_cache(maxsize=64)
def schema_prompt(schema) -> str:
    # Preserve field order and validation constraints. Inline references so
    # providers don't mistake $defs or an unrelated optional plugin for data.
    source = schema.model_json_schema()

    def compact(node):
        if isinstance(node, list):
            return [compact(item) for item in node]
        if not isinstance(node, dict):
            return node
        if "$ref" in node:
            name = node["$ref"].rsplit("/", 1)[-1]
            target = source["$defs"][name]
            if name == "EnvironmentSpec":
                target = {**target, "properties": {k: v for k, v in target["properties"].items()
                          if k in {"id", "name", "purpose", "kind", "template", "runtime"}}}
            return compact(target)
        return {k: ({field: compact(spec) for field, spec in v.items()} if k == "properties" else compact(v))
                for k, v in node.items() if k not in {"title", "$defs", "default", "description"}}

    return json.dumps(compact(source), ensure_ascii=False, separators=(",", ":"))


def cache_path() -> Path:
    return scoped(config.DATA_DIR) / "course-cache.sqlite3"


def cache(key: str, entry: tuple | None = None) -> str | None:
    # Cache loss is recoverable. A locked/corrupt cache must not discard an approved proposal.
    try:
        return _cache(key, entry)
    except (OSError, sqlite3.Error) as exc:
        logger.warning("课程缓存暂不可用 (%s)", type(exc).__name__)
        return None


def _cache(key: str, entry: tuple | None) -> str | None:
    path = cache_path()
    now = time.time()
    identity = (path, key)
    if not entry and identity in _hot:
        value, expires = _hot[identity]
        if expires > now:
            _hot.move_to_end(identity)
            return value
        del _hot[identity]
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path, timeout=0.1)) as db, db:
        db.execute("""CREATE TABLE IF NOT EXISTS proposals (
            key TEXT PRIMARY KEY, role TEXT, model TEXT, version TEXT, source_hash TEXT,
            payload TEXT, validated INTEGER, usage TEXT, created REAL, touched REAL, expires REAL)""")
        if entry:
            role, model, source, value, usage, ttl = entry
            expires = now + ttl
            db.execute("DELETE FROM proposals WHERE expires<=?", (now,))
            db.execute("INSERT OR REPLACE INTO proposals VALUES (?,?,?,?,?,?,1,?,?,?,?)",
                       (key, role, model, VERSION, source, value, canonical(usage), now, now, expires))
            db.execute("DELETE FROM proposals WHERE key IN (SELECT key FROM proposals ORDER BY touched DESC LIMIT -1 OFFSET 1500)")
        else:
            row = db.execute("SELECT payload,expires FROM proposals WHERE key=? AND expires>? AND validated=1",
                             (key, now)).fetchone()
            if not row:
                return None
            value, expires = row
            db.execute("UPDATE proposals SET touched=? WHERE key=?", (now, key))
    _hot[identity] = value, expires
    if len(_hot) > 96:
        _hot.popitem(last=False)
    return value


def discard(key: str) -> None:
    """Remove one invalid cache entry without affecting a running generation."""
    path = cache_path()
    _hot.pop((path, key), None)
    try:
        with closing(sqlite3.connect(path, timeout=0.1)) as db, db:
            db.execute("DELETE FROM proposals WHERE key=?", (key,))
    except (OSError, sqlite3.Error):
        logger.debug("课程缓存无效条目清理失败", exc_info=True)


class Run:
    def __init__(self, save=None, check=None, limits=None, *, model: str | None = None):
        self.save = save
        self.check = check
        self.overrides = dict(limits or {})
        self.limits = {**LIMITS, **self.overrides}
        self.model = model or ""
        self.stats = dict(requests=0, transport_requests=0, prompt_tokens=0, completion_tokens=0, hits=0, shared=0,
                          revisions=0, approved=0, schema_failures=0, fact_failures=0, calls=[], limits=self.limits)
        self.stats.update(estimated_cost_usd=0.0, pricing_status="unknown",
                          priced_calls=0, unpriced_calls=0)
        self.started = time.monotonic()
        self.unit()

    def unit(self):
        self.limits.update(LIMITS, **self.overrides)
        self.baseline = {k: self.stats[k] for k in ("requests", "prompt_tokens", "completion_tokens")}
        self.unit_start_call = len(self.stats["calls"])
        self.unit_started = time.monotonic()
        self.stats.pop("missing", None)

    def planning_budget(self, stages: int, lessons: int | None = None):
        # Allow one revision and two smaller batches per rejected stage.
        if not 1 <= stages <= 12:
            raise ValueError("阶段数超出范围")
        lesson_count = max(stages, lessons or stages)
        self.limits.update(
            requests=max(LIMITS["requests"], 12 + stages * 6),
            # Reserve space for one corrected review and the next outline on short courses.
            prompt_tokens=max(260000, 160000 + lesson_count * 5000),
            completion_tokens=max(LIMITS["completion_tokens"], 80000 + lesson_count * 2500),
            seconds=max(LIMITS["seconds"], 1200 + lesson_count * 45),
        )
        self.limits.update(self.overrides)

    def report(self, **values):
        self.stats.update(values, seconds=round(time.monotonic() - self.started, 2),
                          used={k: self.stats[k] - v for k, v in self.baseline.items()})
        if self.save:
            self.save(self.stats)

    def check_revision(self, targets):
        """Estimate the next edit and its review from calls in this lesson."""
        from .errors import REVISION_LIMIT

        self.remaining("review")
        roles = set(targets) | {"review"}
        recent = {}
        for index in range(len(self.stats["calls"]) - 1, self.unit_start_call - 1, -1):
            call = self.stats["calls"][index]
            if call["role"] in roles and call.get("prompt_tokens"):
                recent.setdefault(call["role"], call)
            if len(recent) == len(roles):
                break
        cost_limit = self.limits.get("budget_usd")
        if cost_limit is not None:
            expected = sum(c.get("estimated_cost_usd") or 0 for c in recent.values())
            if self.stats["estimated_cost_usd"] + expected > cost_limit:
                self.report(missing="review", revision_limit="budget_usd")
                raise HTTPException(429, REVISION_LIMIT)
        for key in self.baseline:
            available = self.limits[key] - (self.stats[key] - self.baseline[key])
            needed = len(roles) if key == "requests" else sum(c.get(key, 0) for c in recent.values())
            if available < needed:
                self.report(missing="review", revision_limit=key)
                raise HTTPException(429, REVISION_LIMIT)

    def remaining(self, role, *, waiting=False):
        if self.check:
            self.check()
        remaining = self.limits["seconds"] - (time.monotonic() - self.unit_started)
        cost_limit = self.limits.get("budget_usd")
        over_cost = (
            cost_limit is not None
            and self.stats.get("estimated_cost_usd", 0) >= float(cost_limit)
        )
        input_exhausted = self.stats["prompt_tokens"] - self.baseline["prompt_tokens"] >= self.limits["prompt_tokens"]
        if remaining <= 0 or over_cost or (not waiting and any(self.stats[k]-v >= self.limits[k] for k, v in self.baseline.items())):
            self.report(missing=role)
            if role == "reverse_review" and input_exhausted and not over_cost and remaining > 0:
                from .errors import REVIEW_INPUT_LIMIT
                raise HTTPException(429, REVIEW_INPUT_LIMIT)
            reason = "费用上限" if over_cost else "时长或请求上限"
            raise HTTPException(429, f"当前生成预算已用尽（{reason}）。尚缺 {role}，已核验对象已保存。")
        return remaining

    async def call(self, provider, role, data, schema, validate=None, *, fresh=False,
                   max_repair_attempts=1, repair_rule="", stop_on_duplicate_failure=False,
                   retry_transport=True):
        if self.check:
            self.check()
        original_provider = provider
        request = model_calling.prepare_provider(provider, role, output_hint=data)
        provider = request.provider
        fallback_queue = course_model_router.fallback_candidates(
            provider, role, lesson_count=model_calling._lesson_count(data)
        )
        fallback_index = 0
        route = provider.get("_course_route", "balanced")
        self.stats.setdefault("routes", {})
        self.stats["routes"][route] = self.stats["routes"].get(route, 0) + 1
        rules = prompts.skill_text("course-compiler")
        if not rules:
            raise HTTPException(500, "缺少课程编译角色规范")
        # Keep shared rules and the current role only; unrelated role
        # instructions increase the prompt and encourage unnecessary work.
        prefix = "- explain " if role == "example" else f"- {role} "
        rules = "\n".join(line for line in rules.splitlines()
                          if (not line.startswith("- ") or line.startswith(prefix))
                          and (role not in {"contract", "review"} or not line.startswith("能力候选")))
        system = (rules + "\n本轮角色 " + role + "。只输出符合如下 JSON Schema 的单个 JSON 对象，不加外壳。\n"
                  + schema_prompt(schema))
        if role == "review":
            system += (
                "\n复核输出只允许 findings 数组。每条 finding 必须同时包含 target、field、"
                "perspective、blocking、evidence、issue、fix 七个字段。evidence 必须逐字复制"
                "本轮对象中的连续文本，不能改写、概括或使用字段外内容。没有明确错误时返回"
                '{"findings":[]}。不要输出顶层 fix、suggestion、severity 或其他字段。'
                "\n若 scope.lesson.design 非空，它是反推引擎给出的逐课设计：再核对 apply 是否落实"
                " design.practice、explain 与 example 是否围绕 design.demo 示范；偏离设计只在导致"
                "无法执行、答案错误或真实矛盾时才阻断。"
            )
        elif role == "activities":
            system += (
                "\napply.outputs 最多 8 项。若一个任务有多个相关结果，请合并为少量可独立判定的字段，"
                "不要把解释、过程、假设或同一结果的不同表述拆成额外输出。"
                "\n当 apply.sample_code 非空时，apply.outputs 必须且只能有 1 个字段，"
                "其 value 就是运行该示例代码得到的完整标准输出（例如 print('ok') 的值就是 ok）；"
                "多行输出用 \\n 换行逐行原样写出，不要省略空行或用逗号拼接；"
                "不要写 output_text=、exit_code= 等标签，不要把输出值与退出码拆成多个字段。"
                "\nquick 和 challenge 的 options 必须至少有两个语义不同的可见选项。"
                "不得通过大小写、空白、标点或同义改写制造重复选项。"
                "先核对 correct 指向的唯一正确项，再填写其 0 起始下标。"
                "\n若 scope.lesson.design 非空，它是反推引擎给出的逐课设计："
                "apply 必须落实 design.practice，quick/challenge 只考 design.demo 与已教能力；"
                "不得引入设计未包含的新工具、新规则或新前置知识。"
                "\n若输入包含 repair 与 revise_only，这是局部修订任务而非重新出题："
                "逐条落实 repair 中指向 activities 的 fix，只修改 revise_only 列出的字段，"
                "其余字段保持原样。被修订的 apply 必须同步改到修复意见所指的代码、输出或说明，"
                "并重新核对 instruction、fixture、sample_code 与 outputs 彼此一致；"
                "不得原样返回未改动的对象。输出完整的新 activities 对象。"
            )
        elif role in ("explain", "example"):
            system += (
                "\n若 scope.lesson.design 非空，它来自反推引擎的逐课设计："
                "demo 是本课示范步骤，practice 是实操任务，evidence 是可观察验收证据，"
                "recover 是纠错策略。explain 围绕 design.demo 的关键步骤与原理展开，"
                "example 给出与 design.demo 一致的完整可运行示范；不得偏离设计引入新前置知识。"
            )
            if isinstance(data, dict) and "repair" in data:
                system += (
                    "\n若输入包含 original、repair 与 revise_only，这是对已有 Section 的局部修订"
                    "而非重新写作：逐条落实 repair 中指向本角色的 fix，只修改被指出的字段"
                    "（title、body、uses），其余字段保持原样。对涉及路径、命令、代码行为或输出"
                    "矛盾的意见，必须真实改写 body 中对应段落与示例代码，使示例、预期现象与"
                    "当前 tasks 的交付约定一致；不得原样返回未改动的对象。输出完整的新 Section 对象。"
                )
            if isinstance(data, dict) and "sibling" in data:
                system += (
                    "\n若输入包含 sibling，这是跨段一致性修订：sibling 是同一课另一段课文的当前版本。"
                    "依据题设、可用资料和独立推导判断冲突来源。参考答案也可能错误。"
                    "若本段有误才修正；若仅另一段或参考答案错误，保留本段正确内容。"
                    "禁止为迁就答案新增题面没有的规则。输出完整的新 Section 对象。"
                )
        elif role == "roadmap":
            system += (
                "\nproject.plugins 必须返回空数组。课程环境的 plugin 与 project_plugin 固定由"
                "Lore 运行时管理，不要填写自定义插件 ID、配置、命令或 URL。"
            )
        elif role == "lab_files":
            system += (
                "\n只返回 {\"files\": {相对路径: 完整文本}}。生成的是可直接随课发布的文本文件"
                "（数据表、日志、配置、说明、示例源码等），不得包含二进制、驱动、调试器、虚拟机、符号文件，"
                "不得依赖尚未生成的其它文件。若任务需要学员自备工具/系统/样本，返回 {\"files\": {}}，"
                "不得编造课程提供的文件。路径不得覆盖 README.md 或跳出课程目录。"
            )
        raw = canonical(data)
        params = {k: provider.get(k) for k in ("provider_id", "id", "api_format", "base_url", "model",
                  "reasoning", "reasoning_variant", "_course_effort", "max_output_tokens")}
        # The repair rule is part of the prompt (it is appended on validation
        # feedback and also describes the role's fixed constraints).  Omitting
        # it reused an old validated outline/review after the rules were
        # tightened, so a retry replayed a stale blocking review in seconds.
        key_parts = [VERSION, llm.is_fixture_mode(), model_runtime.profile_cache_key(provider), role,
                     params, llm.TEMPERATURE, system, raw]
        if repair_rule:
            key_parts.append(repair_rule)
        key = digest(key_parts)
        identity = (asyncio.get_running_loop(), cache_path(), key, fresh, max_repair_attempts,
                    repair_rule, stop_on_duplicate_failure, retry_transport)

        def parse(value):
            # Real gateways frequently return valid JSON with small shape drift
            # such as a one-item string where the contract requires a list.
            # Normalize only the known milestone-plan boundary, then keep the
            # normal Pydantic and graph validators authoritative.
            if schema is MilestonePlan:
                value = coerce_plan_payload(value)
            elif getattr(schema, "__name__", "") == "Activities":
                value = coerce_activities_payload(value)
            elif getattr(schema, "__name__", "") == "Section":
                value = coerce_section_payload(value)
            elif getattr(schema, "__name__", "") == "Review":
                value = coerce_review_payload(value)
            elif getattr(schema, "__name__", "") == "ReverseAssessment":
                from .course_reverse import coerce_reverse_assessment_payload
                value = coerce_reverse_assessment_payload(value)
            elif getattr(schema, "__name__", "") == "ReverseOutline":
                from .course_reverse import coerce_reverse_outline_payload
                value = coerce_reverse_outline_payload(value)
            elif getattr(schema, "__name__", "") == "ReverseReview":
                from .course_reverse import coerce_reverse_review_payload
                value = coerce_reverse_review_payload(value)
            # Some OpenAI-compatible gateways omit a deterministic reference
            # field from section JSON. It can be completed from the immutable
            # lesson scope without inventing content or weakening validation.
            if isinstance(value, dict) and getattr(schema, "__name__", "") == "Section":
                scope = data.get("scope") or {}
                lesson = scope.get("lesson") or {}
                if "uses" not in value and lesson.get("teaches"):
                    value = {**value, "uses": list(lesson["teaches"])}
            obj = schema.model_validate(value)
            if validate:
                try:
                    validate(obj)
                except ValidationError as exc:
                    errors = exc.errors(include_input=False, include_url=False, include_context=False)
                    raise ValueError("；".join(e["msg"] for e in errors[:4])) from exc
            return obj

        def reused(obj, field):
            if self.check:
                self.check()
            self.stats[field] += 1
            self.report(last_role=role, approved=self.stats["approved"]+1)
            return obj

        def review_blocked(candidate) -> bool:
            """A blocking audit is a verdict about one revision, never reusable."""
            if role != "review" and not role.endswith("_review"):
                return False
            for finding in getattr(candidate, "findings", ()) or ():
                if (bool(getattr(finding, "blocking", False))
                        or str(getattr(finding, "severity", "")).casefold() == "blocking"):
                    return True
            return False

        if not fresh and (cached := cache(key)):
            try:
                obj = parse(json.loads(cached))
            except ValueError:
                discard(key)
            else:
                if review_blocked(obj):
                    # Entries written by older versions could still hold a
                    # blocking reverse_review; discard it and review afresh.
                    discard(key)
                else:
                    return reused(obj, "hits")
        if identity in _pending:
            try:
                value = await asyncio.wait_for(asyncio.shield(_pending[identity]), self.remaining(role, waiting=True))
                return reused(parse(value), "shared")
            except asyncio.TimeoutError:
                self.report(missing=role)
                raise HTTPException(429, f"等待 {role} 已超时，可从已通过的对象继续。") from None
            except asyncio.CancelledError:
                if asyncio.current_task().cancelling():
                    raise
                return await self.call(original_provider, role, data, schema, validate, fresh=fresh,
                                       max_repair_attempts=max_repair_attempts, repair_rule=repair_rule,
                                       stop_on_duplicate_failure=stop_on_duplicate_failure,
                                       retry_transport=retry_transport)
        future = asyncio.get_running_loop().create_future()
        _pending[identity] = future
        try:
            feedback = ""
            attempt = 0
            repair_attempts = 0
            empty_attempts = 0
            output_bumps = 0
            last_failure_detail = ""
            while True:
                remaining = self.remaining(role)
                if feedback:
                    self.stats["revisions"] += 1
                self.stats["requests"] += 1
                self.report(last_role=role)
                began = time.monotonic()
                # Keep the provider identity for this concrete attempt. A
                # fallback is selected inside the exception handler, before
                # ``finally`` runs, so reading ``request.provider`` there would
                # incorrectly price the failed primary attempt as the fallback.
                attempt_provider = dict(request.provider)
                info = dict(role=role, attempt=attempt+1, output_limit=request.provider.get("max_output_tokens"),
                            effort=request.provider.get("_course_effort") or provider.get("reasoning_variant") or "inherit",
                            route=route, route_reason=provider.get("_route_reason", "balanced_default"),
                            model=attempt_provider.get("model") or attempt_provider.get("provider_id") or "unknown")
                usage = {}
                parent = llm.request_observer.get()
                prompt = raw + feedback

                def widen_output_budget() -> None:
                    """Give truncated/empty answers more completion room, within a hard cap.

                    Reasoning tokens share the completion budget. Providers do not
                    report how many tokens the hidden reasoning consumed, so a
                    single bump of 50% (capped at 30000) is the safest recovery.
                    """
                    nonlocal request, output_bumps
                    current = int(request.provider.get("max_output_tokens") or 0)
                    if current <= 0 or current >= 30000 or output_bumps >= 2:
                        return
                    ceiling = int(original_provider.get("max_output_tokens") or 30000)
                    widened = min(ceiling, 30000, max(current + 4000, int(current * 1.5)))
                    if widened <= current:
                        return
                    request = request._replace(provider={**request.provider, "max_output_tokens": widened})
                    output_bumps += 1
                    self.stats["output_budget_bumps"] = int(self.stats.get("output_budget_bumps", 0)) + 1

                def observe(event, **fields):
                    if event == "model_request":
                        # ``requests`` is a logical generation/revision count.
                        # Keep provider attempts separate so relay retries are
                        # visible in cost and latency reports.
                        self.stats["transport_requests"] += 1
                        info["transport_attempts"] = info.get("transport_attempts", 0) + 1
                    if event == "model_usage":
                        usage.update(fields)
                    if event == "model_first_chunk":
                        info["first_ms"] = round((time.monotonic()-began)*1000)
                    elif event == "model_first_text":
                        info["first_text_ms"] = round((time.monotonic()-began)*1000)
                    elif event == "model_stream_summary":
                        info.update(fields)
                    if parent:
                        parent(event, role=role, **fields)

                token = llm.request_observer.set(observe)
                text = ""
                try:
                    if llm.is_fixture_mode():
                        from .course_fixtures import fixture
                        text = canonical(fixture(role, data))
                    else:
                        text = await request.execute(
                            [{"role": "system", "content": system},
                             {"role": "user", "content": prompt}],
                            json_mode=True, remaining=remaining,
                        )
                    if info.get("finish_reason") == "length":
                        raise ValueError("输出达到上限被截断，请压缩文字并保留完整结构")
                    value = llm.extract_json(text)
                    # Some relays emit literal line breaks in Markdown bodies.
                    # Keep the normal parser for grading, tools and all other payloads.
                    if value is None and role in {"explain", "example"} and not re.search(
                        r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text
                    ):
                        try:
                            value = json.loads(text, strict=False)
                        except json.JSONDecodeError:
                            pass
                    obj = parse(value)
                    info["status"] = "approved"
                except (ValueError, llm.EmptyModelResponse) as exc:
                    truncated = info.get("finish_reason") == "length"
                    if isinstance(exc, ValidationError):
                        detail = str(exc.errors(include_input=False, include_url=False, include_context=False)[:4])
                    else:
                        detail = str(exc)[:400] if text else "空回复"
                    if truncated:
                        detail = TRUNCATED_REPLY_HINT
                    failure_kind = "truncated" if truncated else (
                        "empty" if not text else (
                            "schema" if isinstance(exc, ValidationError) else "fact"
                        )
                    )
                    info["status"] = "schema_failures" if isinstance(exc, ValidationError) or not text else "fact_failures"
                    info["failure_kind"] = failure_kind
                    info["failure_detail"] = detail[:400]
                    self.stats["last_failure"] = {
                        "role": role, "kind": failure_kind, "detail": detail[:240],
                        "attempt": attempt + 1, "model": info.get("model"),
                        "finish_reason": info.get("finish_reason"),
                    }
                    # Keep a bounded proposal preview in the isolated trace.
                    # It makes shape-drift failures diagnosable without
                    # persisting the full model response or any credentials.
                    observe("validation_failure", detail=detail,
                            output_preview=text[:2000] if text else "")
                    self.stats[info["status"]] += 1
                    if truncated and role == "review":
                        # No JSON after pure reasoning: a smaller review surface
                        # cannot reduce a response that hasn't even started.
                        reasoning_only = not text.strip() and info.get("reasoning_chars")
                        split = data.get("review_fields") and max_repair_attempts
                        if repair_attempts or not (reasoning_only or split):
                            raise ProposalRejected(role, "复核输出已截断，需缩小复核范围") from None
                        if reasoning_only and output_bumps:
                            raise HTTPException(502, "复核连续两次用完输出额度仍未返回结论，已暂停并保留进度。") from None
                        widen_output_budget()
                        if not output_bumps:
                            raise ProposalRejected(role, "复核输出已达到上限") from None
                        repair_attempts += 1
                        attempt += 1
                        feedback = ""
                        continue
                    if not text:
                        # An empty stream is a transport/provider symptom, not a
                        # malformed proposal. Retry the original prompt so we do
                        # not send a misleading repair request that can increase
                        # context size and trigger another empty response.
                        empty_attempts += 1
                        if (
                            role == "reverse_review"
                            and info.get("reasoning_chunks")
                            and output_bumps >= 1
                        ):
                            # Reverse outline review already starts with a wide
                            # budget (18k). One widened retry proved enough in
                            # real runs; further attempts only burn minutes on
                            # reasoning-only output, so stop and report it.
                            raise ProposalRejected(
                                role,
                                "独立审校连续两次只输出推理内容、未给出审校结论；"
                                "请压缩审校范围或使用输出更稳定的模型后重试。",
                            ) from None
                        if empty_attempts < min(3, max_repair_attempts + 2) and not (
                            role == "review" and (max_repair_attempts == 0 or info.get("reasoning_chunks"))
                        ):
                            if truncated:
                                widen_output_budget()
                            feedback = ""
                            attempt += 1
                            continue
                        raise ProposalRejected(role, EMPTY_REPLY_HINT) from None
                    # A repeated validation error means the repair did not
                    # change the failing fact. Stop before sending another
                    # identical request and consuming the remaining budget.
                    if stop_on_duplicate_failure and detail == last_failure_detail:
                        raise ProposalRejected(role, detail) from None
                    if repair_attempts >= max_repair_attempts:
                        raise ProposalRejected(role, detail) from None
                    if truncated:
                        widen_output_budget()
                    repair_attempts += 1
                    last_failure_detail = detail
                    feedback = "\n仅修订当前对象。检查发现：" + detail
                    if repair_rule:
                        feedback += "\n修订规则：" + repair_rule
                    feedback += "\n不要复制原提案的字段形状，按当前 JSON Schema 从头生成完整对象。"
                    if truncated:
                        feedback += "\n上次因达到输出上限被截断：请显著压缩各字段的说明文字，优先保证完整、合法的 JSON。"
                    # Plan and staged planning objects are large and prone to
                    # repeating malformed arrays when the failed JSON is
                    # echoed back. Their repair rules already contain the
                    # required content, so omit the raw proposal to reduce
                    # both cost and runaway repetition.
                    if role not in {"plan", "roadmap", "stage_lessons", "reverse_outline"}:
                        feedback += "\n原提案仅供保留有效教学内容参考：" + text[:4000]
                    attempt += 1
                    continue
                except llm.UnexpectedReasoning as exc:
                    info["status"] = exc.code
                    self.stats["stream_aborts"] = self.stats.get("stream_aborts", 0) + 1
                    if fallback_index < len(fallback_queue) and course_model_router.is_fallbackable(exc):
                        next_provider = fallback_queue[fallback_index]
                        fallback_index += 1
                        request = model_calling.prepare_provider(
                            next_provider, role, output_hint=data
                        )
                        provider = request.provider
                        route = provider.get("_course_route", "balanced")
                        self.stats["fallbacks"] = int(self.stats.get("fallbacks", 0)) + 1
                        self.stats.setdefault("fallback_models", []).append(
                            provider.get("model") or provider.get("provider_id") or "unknown"
                        )
                        info["fallback_model"] = provider.get("model") or provider.get("provider_id")
                        info["status"] = "fallback"
                        attempt += 1
                        feedback = ""
                        continue
                    if not attempt and not (role == "review" and max_repair_attempts == 0):
                        # Some relays ignore both DeepSeek thinking-off fields
                        # while still returning a complete non-stream response.
                        # Switch transport for the retry and keep the strict
                        # reasoning bound and JSON checks intact.
                        request = request._replace(provider={
                            **provider,
                            "_gateway_effort_off": True,
                            "_structured_streaming": False,
                        })
                        attempt += 1
                        continue
                    if role == "review":
                        raise ProposalRejected(role, str(exc)) from None
                    raise HTTPException(502, f"{role} 请求失败。{exc}") from None
                except (llm.ProviderError, llm.ProviderTransientError, llm.LLMDeadlineExceeded,
                        APIError, llm.httpx.HTTPError) as exc:
                    info["status"] = type(exc).__name__
                    if fallback_index < len(fallback_queue) and course_model_router.is_fallbackable(exc):
                        next_provider = fallback_queue[fallback_index]
                        fallback_index += 1
                        request = model_calling.prepare_provider(
                            next_provider, role, output_hint=data
                        )
                        provider = request.provider
                        route = provider.get("_course_route", "balanced")
                        self.stats["fallbacks"] = int(self.stats.get("fallbacks", 0)) + 1
                        self.stats.setdefault("fallback_models", []).append(
                            provider.get("model") or provider.get("provider_id") or "unknown"
                        )
                        info["fallback_model"] = provider.get("model") or provider.get("provider_id")
                        info["status"] = "fallback"
                        attempt += 1
                        feedback = ""
                        continue
                    # A bare SDK APIError can be raised by a gateway error
                    # frame after a successful streaming HTTP response.
                    if retry_transport and not attempt and (
                        type(exc) is APIError or llm._is_transient(exc)
                    ):
                        if isinstance(exc, errors.UpstreamEOFError):
                            request = request._replace(provider={
                                **provider, "_structured_streaming": False
                            })
                        elif (role == "reverse_outline" and isinstance(exc, APIConnectionError)
                              and time.monotonic() - began >= 90
                              and not provider.get("_structured_streaming", llm.provider_adapters.resolve(provider).json_streaming)):
                            # A relay can close a long buffered response before its first byte.
                            request = request._replace(provider={**provider, "_structured_streaming": True})
                        # Retry transport failures without invalidating completed siblings.
                        delay = llm.retry_delay(exc, 1.0)
                        if delay >= self.remaining(role, waiting=True):
                            raise HTTPException(429, f"{role} 上游要求等待 {delay:.0f} 秒，可稍后从已通过的对象继续。") from None
                        await asyncio.sleep(delay)
                        attempt += 1
                        continue
                    raise HTTPException(502, f"{role} 请求失败（{type(exc).__name__}），可从已通过的对象继续。") from None
                finally:
                    llm.request_observer.reset(token)
                    if not usage:
                        received_chars = max(len(text), info.get("text_chars", 0)) + info.get("reasoning_chars", 0)
                        usage.update(prompt_tokens=(len(system+prompt)+1)//2, completion_tokens=(received_chars+1)//2)
                        info["estimated"] = True
                    usage.setdefault("total_tokens", usage.get("prompt_tokens", 0) + usage.get("completion_tokens", 0))
                    if info["output_limit"] and usage.get("completion_tokens", 0) > info["output_limit"] and not info.get("estimated"):
                        info["provider_over_limit"] = True
                    for name, count in usage.items():
                        self.stats[name] = self.stats.get(name, 0) + count
                    estimate = costing.estimate_metrics(
                        usage, str(attempt_provider.get("model") or self.model or "")
                    )
                    if estimate["estimated_cost"] is not None:
                        self.stats["estimated_cost_usd"] = round(
                            float(self.stats.get("estimated_cost_usd", 0.0)) + float(estimate["estimated_cost"]), 6
                        )
                        self.stats["priced_calls"] = int(self.stats.get("priced_calls", 0)) + 1
                        self.stats["pricing_status"] = (
                            "partial" if self.stats.get("unpriced_calls", 0) else "estimated"
                        )
                    else:
                        self.stats["unpriced_calls"] = int(self.stats.get("unpriced_calls", 0)) + 1
                        self.stats["pricing_status"] = (
                            "partial" if self.stats.get("priced_calls", 0) else "token_only"
                        )
                    info.update(usage, ms=round((time.monotonic()-began)*1000))
                    if estimate["estimated_cost"] is not None:
                        info["estimated_cost_usd"] = estimate["estimated_cost"]
                    self.stats["calls"].append(info)
                    self.report()
                if self.check:
                    self.check()
                research = data.get("research") or {}
                ttl = 3600 if data.get("signal") or research.get("sources") else 7*86400
                payload = canonical(obj)
                # A fallback can succeed after the primary model fails. The
                # original cache key then points at the primary model even
                # though the payload was produced by the fallback. Persist a
                # provider-specific key so a later primary call never silently
                # reuses a fallback response.
                final_params = {
                    k: provider.get(k) for k in (
                        "provider_id", "id", "api_format", "base_url", "model",
                        "reasoning", "reasoning_variant", "_course_effort",
                        "max_output_tokens",
                    )
                }
                final_parts = [
                    VERSION, llm.is_fixture_mode(),
                    model_runtime.profile_cache_key(provider), role,
                    final_params, llm.TEMPERATURE, system, raw,
                ]
                if repair_rule:
                    final_parts.append(repair_rule)
                final_key = digest(final_parts)
                # A blocking review is a verdict about one concrete revision,
                # not a reusable proposal. Caching it made every retry replay
                # the same findings in milliseconds without giving the course
                # a chance to be reviewed or repaired again after prompt fixes.
                if not review_blocked(obj) and (not provider.get("api_key") or provider["api_key"] not in payload):
                    cache(final_key, (role, provider.get("model"), digest(raw), payload, usage, ttl))
                future.set_result(obj.model_dump())
                self.report(approved=self.stats["approved"]+1)
                return obj
        except BaseException as exc:
            if not future.done():
                future.set_exception(exc)
                future.exception()
            raise
        finally:
            _pending.pop(identity, None)
