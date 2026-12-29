"""Learning assistant. Template based: it only repeats measured values, so it cannot invent any.

No AI language model is connected. The rules engine makes every decision.
"""
from __future__ import annotations

GLOSSARY = {
    "pip": "For EURUSD a pip is 0.0001. Five-digit prices show tenths of a pip.",
    "spread": "The gap between the ask (buy) and bid (sell) price. It is a cost on every trade.",
    "lot": "Trade size. 1.00 lot of EURUSD is normally 100,000 euros; the app reads the real value from MT5.",
    "atr": "Average True Range: how far price has typically moved per candle. It sets the stop distance, not direction.",
    "rsi": "Relative Strength Index, 0 to 100. Above 50 leans up, below 50 leans down; above 70 or below 30 is stretched.",
    "ema": "Exponential Moving Average: an average that weights recent prices more.",
    "macd": "The gap between the 12 and 26 EMAs, compared with its own 9 EMA. It measures momentum.",
    "stochastic": "Where the close sits in the recent high-low range. 80 and 20 are reference levels.",
    "stop-loss": "The price where you accept the idea was wrong and exit. Gaps can make the loss larger.",
    "take-profit": "The price where you plan to take the gain.",
    "drawdown": "How far equity has fallen from its highest point.",
    "reward:risk": "Planned gain divided by planned loss. 2:1 means aiming to make twice what you risk.",
}

DISCLAIMER = "Demo, signals only. Not financial advice. Indicators do not predict the future."


def define(term: str) -> str:
    key = term.strip().lower().replace("stop loss", "stop-loss").replace("take profit", "take-profit")
    if key in GLOSSARY:
        return f"{key.upper()}: {GLOSSARY[key]}"
    return "I only explain these terms: " + ", ".join(GLOSSARY)


def explain(snap: dict) -> str:
    """Plain-English explanation of the current snapshot."""
    lines = [f"Status: {snap.get('status', 'DATA UNAVAILABLE')} | Decision: {snap.get('side', 'NO TRADE')}"]
    ind = snap.get("indicators")
    if ind:
        lines.append(f"Measured (last completed H1): close {ind['close']:.5f}, EMA20 {ind['ema20']:.5f}, "
                     f"EMA50 {ind['ema50']:.5f}, RSI {ind['rsi']:.1f}, ATR {ind['atr']:.5f}")
    if snap.get("reasons"):
        lines.append("Interpretation by the rules engine:")
        lines += [f"- {r}" for r in snap["reasons"]]
        lines.append(f"Rule score: {snap.get('score', 0)}/100 (not a chance of winning)")
    if snap.get("blocks"):
        lines.append("Why there is no actionable signal:")
        lines += [f"- {b}" for b in snap["blocks"]]
    plan = snap.get("plan")
    if plan:
        lines.append(f"Proposal: {plan['side']} {plan['lot']} lot, entry {plan['entry']}, SL {plan['stop_loss']}, "
                     f"TP {plan['take_profit']}, risk about USD {plan['risk_usd']}, "
                     f"reward:risk {plan['reward_risk']}:1")
    lines.append(DISCLAIMER)
    return "\n".join(lines)


def risk_text(snap: dict) -> str:
    r = snap.get("risk")
    if not r:
        return "Risk data is unavailable. " + DISCLAIMER
    return (f"Equity USD {r['equity']:.2f} | Today's loss {r['daily_loss']:.2f}/{r['daily_cap']:.2f} | "
            f"Open {r['open_positions']} | Trades {r['trades_today']}/{r['max_trades']} | "
            f"Losses in a row {r['consecutive_losses']} | Drawdown {r['drawdown_pct']}% | {DISCLAIMER}")
