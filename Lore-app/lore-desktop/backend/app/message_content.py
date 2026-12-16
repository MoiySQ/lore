"""Plain text extraction for multimodal message content."""
from __future__ import annotations

from typing import Any


def content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(
            part.get("text", "")
            for part in content
            if isinstance(part, dict) and part.get("type") == "text"
        )
    return str(content or "")


def openai_wire_messages(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """openai_chat 外发消息：剔除内部私有键，并映射 tool_calls / role:tool。"""
    wire: list[dict[str, Any]] = []
    for message in messages:
        role = message.get("role")
        if role == "tool":
            wire.append(
                {
                    "role": "tool",
                    "tool_call_id": message.get("tool_call_id") or "",
                    "content": content_text(message.get("content")),
                }
            )
            continue
        content = message.get("content")
        if isinstance(content, list):
            content = [
                {key: value for key, value in part.items() if not str(key).startswith("_")}
                for part in content
                if isinstance(part, dict)
            ]
        entry = {key: value for key, value in message.items() if not str(key).startswith("_")}
        entry["content"] = content
        calls = message.get("tool_calls")
        if calls:
            entry["content"] = content_text(content) or None
            entry["tool_calls"] = [
                {
                    "id": call["id"],
                    "type": "function",
                    "function": {"name": call["name"], "arguments": call["arguments"]},
                }
                for call in calls
            ]
        wire.append(entry)
    return wire
