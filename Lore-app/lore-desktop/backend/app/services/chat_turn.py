"""Accumulate chat events and persist checkpoints and terminal assistant messages."""
from __future__ import annotations

import copy
import re
from typing import Any

from .. import errors, storage

INTERVIEW_START = "<!--INTERVIEW_RESULT-->"


# 任务快照的终态：到点必须立即 checkpoint（不能等 0.6s 节流），保证刷新即见终态。
# timeout 与 done/error/interrupted 同为终态：到点不得再回落 running，刷新即见超时。
_TERMINAL_TASK_STATUSES = ("done", "error", "timeout", "interrupted")


def _task_is_terminal(task: Any) -> bool:
    return isinstance(task, dict) and str(task.get("status") or "") in _TERMINAL_TASK_STATUSES


def _tool_status_from_task(task: dict[str, Any]) -> str:
    """任务状态 → 旧 ToolActivity.status（interrupted 归 error 供旧卡片兜底显示）。"""
    status = str(task.get("status") or "")
    if status == "done":
        return "done"
    if status == "running":
        return "running"
    return "error"


def _accumulate_partial(bucket: dict[str, Any], event: dict[str, Any]) -> None:
    """把已回吐的事件攒进兜底桶：客户端中途断开时靠它把已产出的内容落库。

    同时按事件顺序维护 `bucket["parts"]`——这是回放时正文与工具卡交错的唯一依据。
    """
    _record_part(bucket.setdefault("parts", []), event)
    kind = str(event.get("type") or "")
    if kind == "text":
        bucket["text"].append(str(event.get("content") or ""))
    elif kind == "reasoning":
        bucket["reasoning"].append(str(event.get("content") or ""))
    elif kind == "error":
        bucket["error"] = {key: value for key, value in event.items() if key not in ("type", "message")}
        if not bucket["error"].get("summary"):
            bucket["error"] = errors.make("internal", phase="stream", summary=str(event.get("message") or "回复失败")).to_dict()
    elif kind == "notice":
        message = str(event.get("message") or "")
        if message:
            bucket["notices"].append(message)
    elif kind == "tool_call":
        bucket["tools"].append(
            {
                "id": str(event.get("id") or ""),
                "name": str(event.get("name") or ""),
                "arguments": str(event.get("arguments") or ""),
                "status": "running",
            }
        )
    elif kind == "task_update":
        # 只原位更新父工具卡的 task 快照：不 append parts、不产生 notice（高频进度刷新同一张卡）。
        # 深复制避免后续事件/调用方继续修改同一 dict 污染已落库快照（快照可能很大）。
        target = str(event.get("id") or "")
        task = event.get("task")
        if target and isinstance(task, dict):
            for tool in bucket["tools"]:
                if tool["id"] == target:
                    tool["task"] = copy.deepcopy(task)
                    tool["status"] = _tool_status_from_task(task)
                    break
    elif kind == "tool_result":
        target = str(event.get("id") or "")
        for tool in bucket["tools"]:
            if tool["id"] == target:
                tool.update(
                    {
                        "status": "error" if event.get("is_error") else "done",
                        "result": str(event.get("content") or ""),
                        "isError": bool(event.get("is_error")),
                    }
                )
                # 透传工具结构化元数据（task/lesson/assessment），供前端任务卡与系统状态卡。
                for key in ("task", "lesson", "assessment"):
                    if event.get(key) is not None:
                        tool[key] = copy.deepcopy(event[key])
                break
    elif kind == "usage":
        payload = event.get("usage")
        if isinstance(payload, dict):
            bucket["usage"] = payload


PARTIAL_DISCONNECT_NOTICE = "（本轮输出过程中连接中断，这里只保存了已经产出的部分。）"
PARTIAL_ERROR_NOTICE = "（本轮输出过程中出错，这里只保存了已经产出的部分。）"
TOOL_INTERRUPTED_RESULT = "（本轮在工具返回前结束，未收到执行结果）"

_PART_TEXT_KINDS = ("text", "reasoning", "notice")


def _record_part(parts: list[dict[str, Any]], event: dict[str, Any]) -> None:
    """按事件顺序维护有序 parts（契约同前端 types）。

    text/reasoning 与相邻同类合并；**notice 不合并**——每个 notice 事件独立成一个 part，
    与 `notices` 数组逐条一一对应（前端按条匹配，合并会与 Set 去重后的剩余 notices 错位）。
    `tool_call` 插入 `{type:'tool', tool_id}`，`tool_result`/`usage` 不新增 part
    （工具结果只更新 `tools` 数组里的原条目）。
    """
    kind = str(event.get("type") or "")
    if kind == "tool_call":
        parts.append({"type": "tool", "tool_id": str(event.get("id") or "")})
        return
    if kind not in _PART_TEXT_KINDS:
        return
    text = str(event.get("message") if kind == "notice" else event.get("content") or "")
    if not text:
        return
    if kind in ("text", "reasoning") and parts and parts[-1].get("type") == kind:
        parts[-1]["text"] = str(parts[-1].get("text") or "") + text
    else:
        parts.append({"type": kind, "text": text})


def _bucket_has_output(bucket: dict[str, Any]) -> bool:
    """有正文/思维链/工具才算产出；只有 notice 不建空助手消息。"""
    return bool(
        "".join(bucket.get("text") or []).strip()
        or "".join(bucket.get("reasoning") or []).strip()
        or bucket.get("tools")
        or bucket.get("error")
    )


# 收口标记的展示清洗：与前端 format.ts 的 INTERVIEW_BLOCK 同口径（任意内容、非贪婪）。
INTERVIEW_BLOCK_RE = re.compile(
    r"<!--INTERVIEW_RESULT-->.*?<!--/INTERVIEW_RESULT-->", re.DOTALL
)


def _hidden_spans(merged: str) -> list[tuple[int, int]]:
    """合并正文里的隐藏区间：完整标记块 + 首个未被覆盖的半截标记起至末尾（同前端）。"""
    spans = [(match.start(), match.end()) for match in INTERVIEW_BLOCK_RE.finditer(merged)]

    def covered(pos: int) -> bool:
        return any(start <= pos < end for start, end in spans)

    for pos in range(len(merged) - len(INTERVIEW_START) + 1):
        if not covered(pos) and merged.startswith(INTERVIEW_START, pos):
            spans.append((pos, len(merged)))
            break
    spans.sort()
    return spans


def _keep_outside(merged: str, start: int, end: int, hidden: list[tuple[int, int]]) -> str:
    """取 [start, end) 内未被任何隐藏区间覆盖的部分（多段顺次拼接）。"""
    out: list[str] = []
    cursor = start
    for hole_start, hole_end in hidden:
        if hole_end <= cursor or hole_start >= end:
            continue
        if hole_start > cursor:
            out.append(merged[cursor:hole_start])
        cursor = max(cursor, hole_end)
    if cursor < end:
        out.append(merged[cursor:end])
    return "".join(out)


def _clean_text(text: str) -> str:
    """单段正文清洗：剥标记 + 去首尾空白（与 `_strip_interview_markers` 口径一致）。"""
    return _keep_outside(text, 0, len(text), _hidden_spans(text)).strip()


def _clean_parts(parts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """保序片段清洗（对齐前端 format.ts cleanAssistantParts 的隐藏区间口径）。

    与前端逐块 trim 的唯一区别：这里只对**合并全文**裁一次全局首尾空白并映射回原
    span，保留片段之间（如 `' Hello '` / tool / `' world '`）的内部空白——存储不能丢
    内部空白，否则模型历史与复制出的正文会被粘连成 `Helloworld`。清洗后为空的 text
    片段丢弃，非 text 片段原位不动。结果满足 `join(text parts) == _clean_text(全文)`。
    """
    spans: dict[int, tuple[int, int]] = {}
    merged = ""
    for index, part in enumerate(parts):
        if part.get("type") != "text":
            continue
        piece = str(part.get("text") or "")
        spans[index] = (len(merged), len(merged) + len(piece))
        merged += piece
    hidden = _hidden_spans(merged)

    def is_hidden(pos: int) -> bool:
        return any(start <= pos < end for start, end in hidden)

    kept = [pos for pos in range(len(merged)) if not is_hidden(pos)]
    visible = "".join(merged[pos] for pos in kept)
    left = len(visible) - len(visible.lstrip())
    right = len(visible) - len(visible.rstrip())
    if right:
        kept = kept[: len(kept) - right]
    if left:
        kept = kept[left:]
    keep_set = set(kept)

    result: list[dict[str, Any]] = []
    for index, part in enumerate(parts):
        if part.get("type") != "text":
            result.append(part)
            continue
        start, end = spans[index]
        piece = "".join(merged[pos] for pos in range(start, end) if pos in keep_set)
        if piece:
            result.append({**part, "text": piece})
    return result


def _write_turn(
    session_id: str,
    bucket: dict[str, Any],
    model_label: str | None,
    *,
    turn_id: str | None = None,
    final_reason: str | None = None,
    final: bool = False,
) -> bool:
    """把当前桶落进会话：turn_id 给定时原位 upsert，否则追加（兼容旧调用）。

    这是正常落库与断开兜底的**唯一**来源——桶在 chat 的 emit 里同时看得见 run_agent
    事件与 ToolContext.emit 的工具进度，`outcome` 看不到后者，因此不另用 outcome。

    终态语义（写入助手消息的 `stream_state`）：
    - final_reason="disconnect"：仍在 running 的工具标为中断，state=interrupted；
    - final_reason="error"：state=error；
    - final=True：正常结束，state=completed；
    - 其余为中途 checkpoint，state=streaming。
    无产出（只有 notice）时不建空助手消息，返回 False。
    """
    if final_reason == "disconnect" and turn_id and errors.consume_stop(session_id, turn_id):
        final_reason = "user_stop"
    if final_reason in ("disconnect", "user_stop"):
        bucket["stopped_reason"] = final_reason
        bucket["error"] = errors.make(
            "user_stopped" if final_reason == "user_stop" else "upstream_transport",
            phase="stream", summary="已停止本轮回复。" if final_reason == "user_stop" else "连接意外中断，回复未完成。",
            stopped_reason=final_reason, request_id=turn_id,
            retryable=final_reason != "user_stop",
        ).to_dict()
    if not _bucket_has_output(bucket):
        return False
    text = "".join(bucket.get("text") or [])
    reasoning = "".join(bucket.get("reasoning") or [])
    tools = [dict(tool) for tool in (bucket.get("tools") or [])]
    notices = list(bucket.get("notices") or [])
    parts = [dict(part) for part in (bucket.get("parts") or [])]
    if final_reason is not None:
        for tool in tools:
            if tool.get("status") == "running":
                tool["status"] = "error"
                tool["isError"] = True
                if not str(tool.get("result") or "").strip():
                    tool["result"] = TOOL_INTERRUPTED_RESULT
        if not bucket.get("error"):
            notices.append(PARTIAL_DISCONNECT_NOTICE if final_reason == "disconnect" else PARTIAL_ERROR_NOTICE)
    if final_reason in ("disconnect", "user_stop"):
        stream_state = "interrupted"
    elif final_reason == "error" or bucket.get("error"):
        stream_state = "error"
    elif final:
        stream_state = "completed"
    else:
        stream_state = "streaming"
    parts = _clean_parts(parts)
    if not any(part.get("type") == "text" for part in parts) and text.strip():
        # 兼容手工构造、未带 parts 的桶：补一个清洗后的 text part，保证正文不丢。
        cleaned = _clean_text(text)
        if cleaned:
            parts = [{"type": "text", "text": cleaned}, *parts]
    # 正文口径与前端 cleanAssistantText 一致；`_clean_parts` 只裁全局首尾，故
    # `join(parts.text) == _clean_text(text)` 恒成立（内部边界空白保留在片段里）。
    content = _clean_text(text)
    fields: dict[str, Any] = {
        "reasoning": reasoning or None,
        "tools": tools or None,
        "notices": notices or None,
        "parts": parts or None,
        "model": model_label,
        "stream_state": stream_state,
    }
    if bucket.get("error"):
        fields["error"] = {**bucket["error"], "request_id": turn_id}
    if bucket.get("stopped_reason"):
        fields["stopped_reason"] = bucket["stopped_reason"]
    try:
        if turn_id:
            storage.upsert_turn_message(session_id, turn_id, content=content, **fields)
        else:
            storage.add_message(session_id, "assistant", content, **fields)
    except KeyError:  # 会话被并发删掉：兜底失败不该再抛
        return False
    return True


def _persist_partial(
    session_id: str,
    bucket: dict[str, Any],
    model_label: str | None,
    reason: str = "disconnect",
    turn_id: str | None = None,
) -> bool:
    """兜底落库：保住流式期间已经吐出去的内容（终态覆盖同一 turn_id）。见 `_write_turn`。"""
    return _write_turn(
        session_id, bucket, model_label, turn_id=turn_id, final_reason=reason
    )
