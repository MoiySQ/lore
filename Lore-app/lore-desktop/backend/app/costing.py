"""Provider-agnostic token and currency estimates for course generation."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class TokenPrice:
    input_per_million: float
    output_per_million: float
    cached_input_per_million: float = 0.0
    currency: str = "USD"

    def estimate(self, prompt_tokens: int, completion_tokens: int, cached_tokens: int = 0) -> float:
        uncached = max(0, prompt_tokens - cached_tokens)
        return (
            uncached * self.input_per_million
            + completion_tokens * self.output_per_million
            + cached_tokens * self.cached_input_per_million
        ) / 1_000_000


# Prices are intentionally configurable estimates. Unknown models remain token-only.
DEFAULT_PRICES: dict[str, TokenPrice] = {
    "qwen": TokenPrice(0.30, 0.60),
    "deepseek": TokenPrice(0.27, 1.10),
    "glm": TokenPrice(0.50, 1.50),
    "minimax": TokenPrice(0.50, 2.00),
    "kimi": TokenPrice(0.80, 2.40),
    "gpt": TokenPrice(1.50, 6.00),
    "claude": TokenPrice(3.00, 15.00),
}


def price_for(model: str, overrides: dict[str, Any] | None = None) -> TokenPrice | None:
    name = model.casefold()
    for key, value in (overrides or {}).items():
        if key.casefold() in name and isinstance(value, dict):
            try:
                return TokenPrice(
                    float(value["input_per_million"]),
                    float(value["output_per_million"]),
                    float(value.get("cached_input_per_million", 0)),
                    str(value.get("currency", "USD")),
                )
            except (KeyError, TypeError, ValueError):
                continue
    for key, price in DEFAULT_PRICES.items():
        if key in name:
            return price
    return None


def estimate_metrics(metrics: dict[str, Any], model: str, overrides: dict[str, Any] | None = None) -> dict[str, Any]:
    prompt = int(metrics.get("prompt_tokens") or 0)
    completion = int(metrics.get("completion_tokens") or 0)
    cached = int(metrics.get("prompt_cache_hit_tokens") or 0)
    price = price_for(model, overrides)
    result = {
        "prompt_tokens": prompt,
        "completion_tokens": completion,
        "cached_prompt_tokens": cached,
        "total_tokens": prompt + completion,
        "currency": price.currency if price else None,
        "estimated_cost": round(price.estimate(prompt, completion, cached), 6) if price else None,
        "pricing_status": "estimated" if price else "token_only",
    }
    return result
