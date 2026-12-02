# Claude prices per model, so a run can report what it cost and stop at a budget; one table to update when prices change.
from dataclasses import dataclass


@dataclass(frozen=True)
class Price:
    """US dollars per million tokens. Cache writes (5-minute TTL) cost 1.25x input."""

    input: float
    output: float
    cache_read: float


# Anthropic first-party API prices, November 2026. A model missing here has no cost, so it can't have a budget.
PRICES = {
    "claude-fable-5-2": Price(input=8.00, output=40.00, cache_read=0.20),
    "claude-opus-5-5": Price(input=4.00, output=20.00, cache_read=0.20),
    "claude-opus-5": Price(input=5.00, output=25.00, cache_read=0.50),
    "claude-sonnet-5-5": Price(input=2.00, output=10.00, cache_read=0.10),
    "claude-sonnet-5": Price(input=2.00, output=10.00, cache_read=0.20),
    "claude-sonnet-4-6": Price(input=3.00, output=15.00, cache_read=0.30),
    "claude-haiku-5-5": Price(input=0.10, output=0.50, cache_read=0.01),  # prompts up to 100K tokens
    "claude-haiku-4-5": Price(input=1.00, output=5.00, cache_read=0.10),
}

CACHE_WRITE_MULTIPLIER = 1.25  # 5-minute cache entries, the default for cache_control


def cost_usd(model: str, input_tokens: int, output_tokens: int, cache_read: int = 0, cache_write: int = 0) -> float | None:
    """What these tokens cost on model, or None if the model has no price here.

    input_tokens is the total input, cached tokens included (as langchain-anthropic reports it).
    """
    price = PRICES.get(model)
    if price is None:
        return None
    uncached = max(input_tokens - cache_read - cache_write, 0)
    return (
        uncached * price.input
        + cache_write * price.input * CACHE_WRITE_MULTIPLIER
        + cache_read * price.cache_read
        + output_tokens * price.output
    ) / 1_000_000
