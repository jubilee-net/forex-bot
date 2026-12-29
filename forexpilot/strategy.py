"""Transparent rules engine. The score is a rule score, NOT a probability of winning.

Points (per direction):
  H4 trend (mandatory filter)                                  35
  H1 trend: EMA20 vs EMA50 and close beyond EMA50              25
  H1 momentum: at least 2 of MACD / RSI / Stochastic agree     25  (correlated, so counted ONCE)
  H1 price action: engulfing / hammer / shooting star          15
At least two of the three H1 groups are required, and the score must reach min_rule_score.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

from .patterns import BEARISH, BULLISH, detect_patterns

NEEDED = ("ema20", "ema50", "rsi", "macd_hist", "stoch_k", "stoch_d", "atr")


@dataclass
class Decision:
    side: str = "NO TRADE"               # BUY | SELL | NO TRADE
    score: int = 0
    reasons: list[str] = field(default_factory=list)
    invalidation: list[str] = field(default_factory=list)
    patterns: list[str] = field(default_factory=list)
    h4_trend: str = "unknown"


def trend_of(row) -> str:
    """up / down / mixed from EMA alignment and close position."""
    if row["ema20"] > row["ema50"] and row["close"] > row["ema50"]:
        return "up"
    if row["ema20"] < row["ema50"] and row["close"] < row["ema50"]:
        return "down"
    return "mixed"


def evaluate(h1: pd.DataFrame, h4: pd.DataFrame, min_score: int = 75) -> Decision:
    """Evaluate the LAST row of each frame. Both frames must hold completed candles only."""
    if len(h1) < 60 or len(h4) < 60:
        return Decision(reasons=["Not enough completed candles (need 60 on H1 and H4)"])
    cur, prev = h1.iloc[-1], h1.iloc[-2]
    higher = h4.iloc[-1]
    if any(not np.isfinite(cur[x]) for x in NEEDED) or not np.isfinite(higher["ema50"]):
        return Decision(reasons=["Indicator values are not available"])

    decision = Decision(patterns=detect_patterns(prev, cur, h1["close"].iloc[-5]),
                        h4_trend=trend_of(higher))
    if decision.h4_trend == "mixed":
        decision.reasons.append("H4 trend is mixed, so there is no broad direction")
        return decision

    side = "BUY" if decision.h4_trend == "up" else "SELL"
    buy = side == "BUY"
    reasons = [f"H4 trend is {decision.h4_trend} (+35)"]
    score, groups = 35, 0

    if trend_of(cur) == decision.h4_trend:
        score += 25
        groups += 1
        reasons.append(f"H1 EMA20/EMA50 and close agree with H4 (+25)")
    else:
        reasons.append("H1 trend does not agree with H4")

    votes = [
        ("MACD histogram", cur["macd_hist"] > 0 if buy else cur["macd_hist"] < 0),
        ("RSI side of 50", cur["rsi"] > 50 if buy else cur["rsi"] < 50),
        ("Stochastic", (cur["stoch_k"] > cur["stoch_d"] and cur["stoch_k"] < 80) if buy
         else (cur["stoch_k"] < cur["stoch_d"] and cur["stoch_k"] > 20)),
    ]
    agreeing = [name for name, ok in votes if ok]
    if len(agreeing) >= 2:
        score += 25
        groups += 1
        reasons.append(f"Momentum agrees: {', '.join(agreeing)} (+25, counted once)")
    else:
        reasons.append("Momentum does not agree (needs 2 of MACD, RSI, Stochastic)")

    wanted, against = (BULLISH, BEARISH) if buy else (BEARISH, BULLISH)
    matched = sorted(wanted.intersection(decision.patterns))
    if matched:
        score += 15
        groups += 1
        reasons.append(f"Price action: {', '.join(matched)} (+15)")

    vetoes = []
    if (buy and cur["rsi"] >= 70) or (not buy and cur["rsi"] <= 30):
        vetoes.append(f"RSI {cur['rsi']:.1f} is stretched; not chasing the move")
    if against.intersection(decision.patterns):
        vetoes.append("Last candle shows an opposing pattern")
    if "doji" in decision.patterns:
        vetoes.append("Last candle is a doji (indecision)")

    decision.score = score
    decision.reasons = reasons + vetoes
    if vetoes or groups < 2 or score < min_score:
        if not vetoes:
            decision.reasons.append(f"Not enough independent confirmation (score {score}, need {min_score})")
        return decision

    decision.side = side
    decision.invalidation = [
        "The next H1 candle closes (the signal expires)",
        f"Price reaches the stop-loss level before you act",
        "Price moves too far from the proposed entry",
        "Any safety filter fails (spread, news, session, risk limits, data)",
    ]
    return decision
