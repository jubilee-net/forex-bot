"""Candlestick patterns. Context only - never a standalone signal."""
from __future__ import annotations

from typing import Mapping


def detect_patterns(prev: Mapping, cur: Mapping, prior_close: float | None = None) -> list[str]:
    """Detect patterns on `cur`. `prior_close` (close a few bars back) gives hammer/star context."""
    o, h, l, c = (float(cur[x]) for x in ("open", "high", "low", "close"))
    po, pc = float(prev["open"]), float(prev["close"])
    rng = h - l
    if rng <= 0:
        return []
    body = abs(c - o)
    upper, lower = h - max(o, c), min(o, c) - l
    found: list[str] = []
    if body <= 0.1 * rng:
        found.append("doji")
    else:
        if c > o and pc < po and o <= pc and c >= po and body > abs(pc - po):
            found.append("bullish_engulfing")
        if c < o and pc > po and o >= pc and c <= po and body > abs(pc - po):
            found.append("bearish_engulfing")
        after_fall = prior_close is None or pc < prior_close
        after_rise = prior_close is None or pc > prior_close
        if lower >= 2 * body and upper <= body and after_fall:
            found.append("hammer")
        if upper >= 2 * body and lower <= body and after_rise:
            found.append("shooting_star")
    return found


BULLISH = {"bullish_engulfing", "hammer"}
BEARISH = {"bearish_engulfing", "shooting_star"}
