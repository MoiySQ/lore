"""Bound chat history before sending it to a model with a known context window."""
from __future__ import annotations

from typing import Any


def estimate(value: Any) -> int:
    if isinstance(value, str):
        ascii_count = sum(character.isascii() for character in value)
        return (ascii_count + 2) // 3 + (len(value) - ascii_count) * 2
    if isinstance(value, list):
        return sum(estimate(item) for item in value)
    if isinstance(value, dict):
        if value.get("type") in {"image_url", "input_image"}:
            return 1600
        return 6 + sum(estimate(key) + estimate(item) for key, item in value.items())
    return 4


def limit_messages(
    provider: dict, messages: list[dict], tools: list[dict], first_user: int, current_user: int
) -> list[dict]:
    # The local estimate uses extra room for protocol envelopes and tokenizer differences.
    window = provider.get("context_window") or 32_000
    output = provider.get("max_output_tokens") or min(4096, window // 4)
    budget = int(window * 0.9) - output - estimate(tools)
    prefix, current = messages[:first_user], messages[current_user:]
    remaining = budget - estimate(prefix) - estimate(current)
    if remaining < 0:
        raise ValueError("本轮消息、附件或工具结果超出模型上下文。请缩短输入、减少附件或选择更大的上下文窗口。")
    rounds: list[list[dict]] = []
    for message in messages[first_user:current_user]:
        if message["role"] == "user":
            rounds.append([])
        if rounds:
            rounds[-1].append(message)
    selected = []
    for turn in reversed(rounds):
        cost = estimate(turn)
        if cost > remaining:
            break
        selected.append(turn)
        remaining -= cost
    history = [message for turn in reversed(selected) for message in turn]
    return [*prefix, *history, *current]
