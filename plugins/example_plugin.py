"""Sample plugin: shows both schema styles and proves the auto-registration path.

Put your own .py files next to this one and reload JARVIS - every @tool function
below becomes callable by the LLM exactly like a built-in tool.
"""
from __future__ import annotations

import random

from jarvis.tools.registry import RISK_SAFE, tool


@tool(
    description="Roll a dice and return the result. Useful for games and coin-flip decisions.",
    risk=RISK_SAFE,
    examples=["roll a dice", "roll 20"],
)
def roll_dice(ctx, sides: int = 6) -> dict:
    if sides < 2 or sides > 100:
        raise ValueError("sides must be between 2 and 100")
    return {"sides": sides, "rolled": random.randint(1, sides)}


@tool(
    name="flip_coin",
    description="Flip a coin and return heads or tails.",
    risk=RISK_SAFE,
    parameters={
        "type": "object",
        "properties": {},
    },
)
def flip_coin(ctx) -> dict:
    return {"result": random.choice(["heads", "tails"])}


@tool(
    name="echo_word",
    description="Repeat a word back the given number of times (demonstrates schema inference).",
    risk=RISK_SAFE,
)
def echo_word(ctx, word: str, times: int = 1) -> dict:
    word = str(word)[:50]
    times = max(1, min(20, int(times)))
    return {"text": " ".join([word] * times)}


def setup(registry) -> None:
    """Optional entry point called after import; tools were already auto-registered."""
    return None
