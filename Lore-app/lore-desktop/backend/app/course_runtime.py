"""Scoped proposal cache, single flight and metering for the course compiler."""
from __future__ import annotations

import asyncio
from collections import OrderedDict
from contextlib import closing
from contextvars import ContextVar
from functools import lru_cache
import logging
from pathlib import Path
import sqlite3
import time

from fastapi import HTTPException
from openai import APIError
from pydantic import ValidationError

from . import config, errors, llm, model_calling, model_runtime, prompts
from .course_facts import VERSION, canonical, digest
from .scope import scoped

_hot = OrderedDict()
_pending = {}
logger = logging.getLogger(__name__)
current: ContextVar[Run | None] = ContextVar("course_run", default=None)
LIMITS = dict(requests=18, prompt_tokens=120000, completion_tokens=60000, seconds=900)


class ProposalRejected(HTTPException):
    """Only a rejected proposal may trigger a narrower review."""

    def __init__(self, role, detail):
        super().__init__(502, f"{role} 对象未通过检查，已保留其他结果。{detail[:280]}")


@lru_cache(maxsize=64)
def schema_prompt(schema) -> str:
    return canonical(schema.model_json_schema())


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
    def __init__(self, save=None, check=None, limits=None):
        self.save = save
        self.check = check
        self.overrides = dict(limits or {})
        self.limits = {**LIMITS, **self.overrides}
        self.stats = dict(requests=0, transport_requests=0, prompt_tokens=0, completion_tokens=0, hits=0, shared=0,
                          revisions=0, approved=0, schema_failures=0, fact_failures=0, calls=[], limits=self.limits)
        self.started = time.monotonic()
        self.unit()

    def unit(self):
        self.limits.update(LIMITS, **self.overrides)
        self.baseline = {k: self.stats[k] for k in ("requests", "prompt_tokens", "completion_tokens")}
        self.unit_started = time.monotonic()
        self.stats.pop("missing", None)

    def planning_budget(self, stages: int):
        # Contract, three perspectives, roadmap, one batch per stage and
        # up to one repair per batch. Keep the original timer and usage.
        if not 1 <= stages <= 12:
            raise ValueError("阶段数超出范围")
        self.limits.update(requests=max(LIMITS["requests"], 5 + stages * 2))
        self.limits.update(self.overrides)

    def report(self, **values):
        self.stats.update(values, seconds=round(time.monotonic() - self.started, 2),
                          used={k: self.stats[k] - v for k, v in self.baseline.items()})
        if self.save:
            self.save(self.stats)

    def remaining(self, role, *, waiting=False):
        if self.check:
            self.check()
        remaining = self.limits["seconds"] - (time.monotonic() - self.unit_started)
        if remaining <= 0 or (not waiting and any(self.stats[k]-v >= self.limits[k] for k, v in self.baseline.items())):
            self.report(missing=role)
            raise HTTPException(429, f"当前生成预算已用尽。尚缺 {role}，继续时至少需 1 次请求，已核验对象已保存。")
        return remaining

    async def call(self, provider, role, data, schema, validate=None, *, fresh=False,
                   max_repair_attempts=1, repair_rule="", stop_on_duplicate_failure=False,
                   retry_transport=True):
        if self.check:
            self.check()
        original_provider = provider
        request = model_calling.prepare_provider(provider, role, output_hint=data)
        provider = request.provider
        rules = prompts.skill_text("course-compiler")
        if not rules:
            raise HTTPException(500, "缺少课程编译角色规范")
        # Keep shared rules and the current role only; unrelated role
        # instructions increase the prompt and encourage unnecessary work.
        role_lines = tuple(f"- {name} " for name in
                           ("contract", "project", "discipline", "teaching",
                            "plan", "roadmap", "stage_lessons", "activities", "explain", "review"))
        prefix = "- explain " if role == "example" else f"- {role} "
        rules = "\n".join(line for line in rules.splitlines()
                          if not line.startswith(role_lines) or line.startswith(prefix))
        system = (rules + "\n本轮角色 " + role + "。只输出符合如下 JSON Schema 的单个 JSON 对象，不加外壳。\n"
                  + schema_prompt(schema))
        raw = canonical(data)
        params = {k: provider.get(k) for k in ("provider_id", "id", "api_format", "base_url", "model",
                  "reasoning", "reasoning_variant", "_course_effort", "max_output_tokens")}
        key = digest([VERSION, llm.is_fixture_mode(), model_runtime.profile_cache_key(provider),
                      params, llm.TEMPERATURE, system, raw])
        identity = (asyncio.get_running_loop(), cache_path(), key, fresh, max_repair_attempts,
                    repair_rule, stop_on_duplicate_failure, retry_transport)

        def parse(value):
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

        if not fresh and (cached := cache(key)):
            try:
                obj = schema.model_validate_json(cached)
                if validate:
                    validate(obj)
            except ValueError:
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
            last_failure_detail = ""
            while True:
                remaining = self.remaining(role)
                if feedback:
                    self.stats["revisions"] += 1
                self.stats["requests"] += 1
                self.report(last_role=role)
                began = time.monotonic()
                info = dict(role=role, attempt=attempt+1, output_limit=request.provider.get("max_output_tokens"),
                            effort=request.provider.get("_course_effort") or provider.get("reasoning_variant") or "inherit")
                usage = {}
                parent = llm.request_observer.get()
                prompt = raw + feedback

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
                    obj = parse(llm.extract_json(text))
                    info["status"] = "approved"
                except (ValueError, llm.EmptyModelResponse) as exc:
                    if isinstance(exc, ValidationError):
                        detail = str(exc.errors(include_input=False, include_url=False, include_context=False)[:4])
                    else:
                        detail = str(exc)[:400] if text else "空回复"
                    info["status"] = "schema_failures" if isinstance(exc, ValidationError) or not text else "fact_failures"
                    observe("validation_failure", detail=detail)
                    self.stats[info["status"]] += 1
                    if info.get("finish_reason") == "length" and role == "review":
                        raise ProposalRejected(role, "复核输出已截断，需缩小复核范围") from None
                    if not text:
                        # An empty stream is a transport/provider symptom, not a
                        # malformed proposal. Retry the original prompt so we do
                        # not send a misleading repair request that can increase
                        # context size and trigger another empty response.
                        empty_attempts += 1
                        if empty_attempts < min(3, max_repair_attempts + 2) and not (
                            role == "review" and (max_repair_attempts == 0 or info.get("reasoning_chunks"))
                        ):
                            feedback = ""
                            attempt += 1
                            continue
                        raise ProposalRejected(role, detail) from None
                    # A repeated validation error means the repair did not
                    # change the failing fact. Stop before sending another
                    # identical request and consuming the remaining budget.
                    if stop_on_duplicate_failure and detail == last_failure_detail:
                        raise ProposalRejected(role, detail) from None
                    if repair_attempts >= max_repair_attempts:
                        raise ProposalRejected(role, detail) from None
                    repair_attempts += 1
                    last_failure_detail = detail
                    feedback = "\n仅修订当前对象。检查发现：" + detail
                    if repair_rule:
                        feedback += "\n修订规则：" + repair_rule
                    feedback += "\n原提案：" + text[:12000]
                    attempt += 1
                    continue
                except llm.UnexpectedReasoning as exc:
                    info["status"] = exc.code
                    self.stats["stream_aborts"] = self.stats.get("stream_aborts", 0) + 1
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
                    # A bare SDK APIError can be raised by a gateway error
                    # frame after a successful streaming HTTP response.
                    if retry_transport and not attempt and (
                        type(exc) is APIError or llm._is_transient(exc)
                    ):
                        if isinstance(exc, errors.UpstreamEOFError):
                            request = request._replace(provider={
                                **provider, "_structured_streaming": False
                            })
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
                    info.update(usage, ms=round((time.monotonic()-began)*1000))
                    self.stats["calls"].append(info)
                    self.report()
                if self.check:
                    self.check()
                research = data.get("research") or {}
                ttl = 3600 if data.get("signal") or research.get("sources") else 7*86400
                payload = canonical(obj)
                if not provider.get("api_key") or provider["api_key"] not in payload:
                    cache(key, (role, provider.get("model"), digest(raw), payload, usage, ttl))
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
