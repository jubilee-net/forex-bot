"""Event-driven backtest that reuses the live strategy and sizing code.

Candle prices are BID prices (MT5 convention). Entry is at the NEXT H1 open.
If stop and target are both touched in one candle, the STOP is assumed first.
No parameters are optimised here; the in-sample / out-of-sample split shows stability only.
"""
from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from datetime import timedelta, timezone

import numpy as np
import pandas as pd

from . import sessions
from .indicators import add_indicators
from .limits import NAIROBI, daily_cap
from .risk import PlanRejected, SymbolSpec, build_plan
from .strategy import evaluate


@dataclass
class Trade:
    side: str
    entry_time: str
    exit_time: str
    entry: float
    exit: float
    lot: float
    pnl: float
    outcome: str


@dataclass
class Result:
    trades: list = field(default_factory=list)
    equity: list = field(default_factory=list)     # (time, mark-to-market equity)
    warnings: list = field(default_factory=list)
    start_equity: float = 10_000.0
    halted_at: str = ""


def run_backtest(h1: pd.DataFrame, h4: pd.DataFrame, spec: SymbolSpec, settings, news_events=None,
                 spread_pips: float = 1.0, ignore_drawdown_pause: bool = False) -> Result:
    """`h1`/`h4` need time (UTC candle open), open, high, low, close and optionally spread (points)."""
    h1, h4 = add_indicators(h1).reset_index(drop=True), add_indicators(h4).reset_index(drop=True)
    h4_close = h4["time"] + timedelta(hours=4)
    result = Result(start_equity=settings.initial_reference_usd)
    pip = spec.pip
    value = spec.tick_value / spec.tick_size
    slip = settings.slippage_pips * pip
    if news_events is None:
        result.warnings.append("NEWS FILTER NOT APPLIED: no historical calendar file was supplied")
    result.warnings += [
        "Spread is modelled from the larger of the candle spread and the configured spread; real spread can spike",
        "Intrabar order is unknown: stop is assumed to be hit before target",
        "Losing-streak pause is assumed acknowledged at the next Nairobi day (live needs your review)",
        "Holidays are only applied if listed in FP_BLOCKED_DATES",
    ]
    blackout = timedelta(minutes=settings.news_blackout_minutes)
    news_times = sorted(e.time for e in (news_events or []) if e.impact == "high" and e.currency in ("EUR", "USD"))

    balance = high_water = settings.initial_reference_usd
    position = None
    day = None
    day_equity, day_trades, losses, day_loss = balance, 0, 0, 0.0

    for i in range(60, len(h1)):
        bar = h1.iloc[i]
        t = bar["time"].to_pydatetime()
        spread = max(float(bar.get("spread", 0) or 0) * spec.point, spread_pips * pip)
        local_day = t.astimezone(NAIROBI).date()
        if local_day != day:
            day, day_trades, losses, day_loss = local_day, 0, 0, 0.0
            day_equity = balance
            if position:
                day_equity += _floating(position, bar["open"], spread, value)

        # 1. Signal from the previous (completed) candle, filled at this candle's open.
        halted = bool(result.halted_at) and not ignore_drawdown_pause
        if (position is None and not halted and day_trades < settings.max_trades_per_day
                and losses < settings.max_consecutive_losses and day_loss < daily_cap(settings)
                and h1.iloc[i - 1]["time"] + timedelta(hours=1) == bar["time"]       # no fill across gaps
                and sessions.market_open(t, settings) and sessions.active_sessions(t, settings)
                and spread / pip <= settings.max_spread_pips + 1e-9
                and not any(abs(t - n) <= blackout for n in news_times)):
            n4 = int(h4_close.searchsorted(bar["time"], side="right"))     # only H4 closed by now
            decision = evaluate(h1.iloc[max(0, i - 60):i], h4.iloc[max(0, n4 - 60):n4], settings.min_rule_score)
            if decision.side != "NO TRADE":
                bid = float(bar["open"])
                try:
                    plan = build_plan(decision.side, bid, bid + spread, float(h1.iloc[i - 1]["atr"]),
                                      balance, spec, settings)
                except PlanRejected:
                    plan = None
                if plan and day_loss + plan.risk_usd <= daily_cap(settings) + 1e-9:
                    sign = 1 if plan.side == "BUY" else -1
                    position = {"plan": plan, "fill": plan.entry + sign * slip, "time": t, "swap": 0.0,
                                "night": t.astimezone(sessions.NEW_YORK) + timedelta(hours=7)}
                    day_trades += 1

        # 2. Manage the open position inside this candle.
        if position:
            plan = position["plan"]
            buy = plan.side == "BUY"
            night = t.astimezone(sessions.NEW_YORK) + timedelta(hours=7)   # rolls at 17:00 NY
            if night.date() > position["night"].date():
                pips = settings.swap_long_pips if buy else settings.swap_short_pips
                times = 3 if position["night"].weekday() == 2 else 1      # triple swap Wednesday
                position["swap"] += pips * pip * value * plan.lot * times
                position["night"] = night
            add = 0.0 if buy else spread                                   # sells exit at ask
            low, high, opening = bar["low"] + add, bar["high"] + add, bar["open"] + add
            hit_sl = low <= plan.stop_loss if buy else high >= plan.stop_loss
            hit_tp = high >= plan.take_profit if buy else low <= plan.take_profit
            price, outcome = None, ""
            if hit_sl:
                raw = min(opening, plan.stop_loss) if buy else max(opening, plan.stop_loss)   # gaps
                price, outcome = raw - slip if buy else raw + slip, "stop"
            elif hit_tp:
                price, outcome = plan.take_profit, "target"
            elif i == len(h1) - 1:
                price, outcome = bar["close"] + add, "end of data"
            if price is not None:
                pnl = ((price - position["fill"]) if buy else (position["fill"] - price)) * value * plan.lot
                pnl += position["swap"] - settings.commission_per_lot_usd * plan.lot
                balance += pnl
                result.trades.append(Trade(plan.side, position["time"].isoformat(), t.isoformat(),
                                           round(position["fill"], spec.digits), round(float(price), spec.digits),
                                           plan.lot, round(float(pnl), 2), outcome))
                losses = losses + 1 if pnl < 0 else 0
                position = None

        equity = balance + (_floating(position, bar["close"], spread, value) if position else 0.0)
        day_loss = max(day_loss, day_equity - equity)
        high_water = max(high_water, equity)
        if not result.halted_at and (high_water - equity) / high_water * 100 >= settings.max_drawdown_pct:
            result.halted_at = t.isoformat()
        result.equity.append((t.isoformat(), round(float(equity), 2)))
    return result


def _floating(position, bid, spread, value) -> float:
    plan = position["plan"]
    move = (bid - position["fill"]) if plan.side == "BUY" else (position["fill"] - (bid + spread))
    return float(move * value * plan.lot + position["swap"])


def metrics(trades: list, equity: list, start: float) -> dict:
    pnls = np.array([t.pnl for t in trades], dtype=float)
    wins, losses = pnls[pnls > 0], pnls[pnls < 0]
    curve = np.array([start] + [e for _, e in equity], dtype=float)
    peak = np.maximum.accumulate(curve)
    gross_loss = -losses.sum()
    pf = float(wins.sum() / gross_loss) if gross_loss > 0 else (math.inf if wins.size else 0.0)
    return {
        "trades": int(pnls.size),
        "win_rate_pct": round(float(wins.size / pnls.size * 100), 1) if pnls.size else 0.0,
        "expectancy_usd": round(float(pnls.mean()), 2) if pnls.size else 0.0,
        "profit_factor": "no losses" if math.isinf(pf) else round(pf, 2),
        "net_profit_usd": round(float(pnls.sum()), 2),
        "max_drawdown_pct": round(float(((peak - curve) / peak).max() * 100), 2),
        "average_win_usd": round(float(wins.mean()), 2) if wins.size else 0.0,
        "average_loss_usd": round(float(losses.mean()), 2) if losses.size else 0.0,
    }


def report(result: Result, split: float = 0.7) -> dict:
    """Overall metrics plus chronological in-sample / out-of-sample and four folds."""
    def part(a: int, b: int) -> dict:
        eq = result.equity[a:b]
        if not eq:
            return metrics([], [], result.start_equity)
        first, last = eq[0][0], eq[-1][0]
        start = result.equity[a - 1][1] if a else result.start_equity
        return {"from": first, "to": last,
                **metrics([t for t in result.trades if first <= t.entry_time <= last], eq, start)}

    n = len(result.equity)
    cut = int(n * split)
    out = {"overall": metrics(result.trades, result.equity, result.start_equity),
           "in_sample_70pct": part(0, cut), "out_of_sample_30pct": part(cut, n),
           "folds": [part(n * k // 4, n * (k + 1) // 4) for k in range(4)],
           "drawdown_pause_hit_at": result.halted_at or "never", "warnings": list(result.warnings)}
    if len(result.trades) < 100:
        out["warnings"].append(f"Only {len(result.trades)} trades: too few to judge the strategy")
    out["trade_list"] = [asdict(t) for t in result.trades]
    return out


def resample_h4(h1: pd.DataFrame, offset_hours: float = 0.0) -> pd.DataFrame:
    """Build H4 candles from H1, aligned to broker server time."""
    shift = pd.Timedelta(hours=offset_hours)
    idx = h1.set_index(h1["time"] + shift)
    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    out = idx.resample("4h", origin="epoch").agg(agg).dropna()
    out.index = out.index - shift
    return out.rename_axis("time").reset_index()
