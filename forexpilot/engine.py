"""Runs every check in order and produces one snapshot. Anything uncertain means NO TRADE."""
from __future__ import annotations

import json
import logging
import os
from dataclasses import asdict
from datetime import datetime, timedelta, timezone

from . import limits, news, sessions
from .indicators import add_indicators
from .mt5_adapter import DataUnavailable
from .risk import PlanRejected, build_plan
from .state import StateError, StateStore
from .strategy import evaluate

log = logging.getLogger(__name__)


def _expiry_from(candle_open: datetime) -> datetime:
    """Signal from the H1 candle opened at T is valid until the NEXT candle closes (T+2h)."""
    return candle_open + timedelta(hours=2)


def run_cycle(adapter, settings, now: datetime | None = None) -> dict:
    """Return a JSON-friendly snapshot. `adapter` may be None when MT5 is unavailable."""
    now = now or datetime.now(timezone.utc)
    snap: dict = {"time": now.isoformat(), "mode": "DEMO / SIGNALS ONLY", "status": "DATA UNAVAILABLE",
                  "side": "NO TRADE", "blocks": [], "reasons": [], "market": None, "risk": None,
                  "plan": None, "signal": None, "indicators": None, "news": None,
                  "sessions": sessions.active_sessions(now, settings),
                  "market_open": sessions.market_open(now, settings)}
    if adapter is None:
        snap["blocks"].append("MT5 is not connected")
        return snap
    store = StateStore(settings.data_dir)
    try:
        view = adapter.account_view(now)
        with store.locked():
            state = limits.update_state(store.load(), view, now, settings)
            store.save(state)
        snap["risk"] = risk_summary(state, view, settings)
        market = adapter.market_data(now)
    except (DataUnavailable, StateError, ValueError) as exc:
        snap["blocks"].append(str(exc))
        if not snap["market_open"]:
            snap["blocks"].append("Market is closed (weekend or blocked date)")
        return snap
    except Exception as exc:                      # fail closed on anything unexpected
        log.exception("Unexpected error")
        snap["blocks"].append(f"Unexpected error ({type(exc).__name__}); see logs")
        return snap

    pip = market.spec.pip
    spread_pips = (market.ask - market.bid) / pip
    snap["market"] = {"bid": market.bid, "ask": market.ask, "spread_pips": round(spread_pips, 2),
                      "tick_time": market.tick_time.isoformat(), "server": market.server,
                      "digits": market.spec.digits}
    h1, h4 = add_indicators(market.h1), add_indicators(market.h4)
    last = h1.iloc[-1]
    candle_open = last["time"].to_pydatetime()
    snap["indicators"] = {k: float(last[k]) for k in
                          ("ema20", "ema50", "rsi", "macd", "macd_signal", "macd_hist",
                           "stoch_k", "stoch_d", "atr", "close")}
    decision = evaluate(h1, h4, settings.min_rule_score)
    snap.update(reasons=decision.reasons, score=decision.score, h4_trend=decision.h4_trend,
                patterns=decision.patterns, invalidation=decision.invalidation,
                candle=candle_open.isoformat(), candidate=decision.side)

    blocks = snap["blocks"]
    news_status = news.check_news(now, settings, market.common_dir)
    snap["news"] = {"ok": news_status.ok, "message": news_status.message,
                    "upcoming": [{**asdict(e), "time": e.time.isoformat()} for e in news_status.upcoming]}
    if not snap["market_open"]:
        blocks.append("Market is closed (weekend or blocked date)")
    if not snap["sessions"]:
        blocks.append("Outside the London and New York sessions")
    if not news_status.ok:
        blocks.append(news_status.message)
    if spread_pips > settings.max_spread_pips + 1e-9:
        blocks.append(f"Spread {spread_pips:.2f} pips is above the {settings.max_spread_pips} pip limit")

    plan = None
    if decision.side != "NO TRADE":
        try:
            stop_guess = last["atr"] * settings.atr_stop_multiplier
            entry = market.ask if decision.side == "BUY" else market.bid
            sign = 1 if decision.side == "BUY" else -1
            check = adapter.loss_per_lot(decision.side, entry, entry - sign * stop_guess)
            first = build_plan(decision.side, market.bid, market.ask, float(last["atr"]), market.equity,
                               market.spec, settings)
            # Re-check at the final stop level, which may be wider than ATR x multiplier.
            check = adapter.loss_per_lot(decision.side, first.entry, first.stop_loss)
            plan = build_plan(decision.side, market.bid, market.ask, float(last["atr"]), market.equity,
                              market.spec, settings, check)
        except (PlanRejected, DataUnavailable) as exc:
            blocks.append(str(exc))

    try:
        with store.locked():
            state = store.load()
            blocks.extend(limits.block_reasons(state, view, settings, plan.risk_usd if plan else 0.0))
            signal = _signal(state, decision, plan, blocks, market, candle_open, now, float(last["atr"]), settings)
            store.save(state)
    except StateError as exc:
        blocks.append(str(exc))
        snap["status"] = "BLOCKED"
        return snap

    snap["signal"] = signal
    if signal and signal["active"] and not blocks:
        snap["side"], snap["status"], snap["plan"] = signal["side"], "SIGNAL", signal["plan"]
    else:
        snap["status"] = "BLOCKED" if blocks else "NO TRADE"
    return snap


def _signal(state, decision, plan, blocks, market, candle_open, now, atr, settings) -> dict:
    """One signal per completed H1 candle. Once invalidated it stays invalidated."""
    current = state.signal
    key = candle_open.isoformat()
    if current and current["active"]:
        side, p = current["side"], current["plan"]
        price = market.ask if side == "BUY" else market.bid
        exit_price = market.bid if side == "BUY" else market.ask
        why = None
        if now >= datetime.fromisoformat(current["expires"]):
            why = "Expired"
        elif blocks:
            why = blocks[0]
        elif (side == "BUY" and exit_price <= p["stop_loss"]) or (side == "SELL" and exit_price >= p["stop_loss"]):
            why = "Price reached the stop-loss level"
        elif abs(price - p["entry"]) > settings.max_entry_drift_atr * atr:
            why = "Price moved too far from the entry"
        elif current["candle"] != key and decision.side != side:
            why = "The new H1 candle no longer supports it"
        if why:
            current.update(active=False, ended=why)
    fresh = current.get("candle") != key if current else True
    still_live = bool(current and current["active"])
    if fresh and not still_live and plan is not None and not blocks and now < _expiry_from(candle_open):
        current = {"candle": key, "side": decision.side, "plan": asdict(plan), "active": True,
                   "ended": "", "expires": _expiry_from(candle_open).isoformat(), "recorded": False}
    state.signal = current
    return dict(current) if current else {}


def risk_summary(state, view, settings) -> dict:
    return {"equity": view.equity, "floating": view.floating, "open_positions": view.open_positions,
            "day": state.day, "day_start_equity": state.day_start_equity,
            "daily_loss": state.day_loss_usd, "daily_cap": limits.daily_cap(settings),
            "trades_today": state.trades_today, "max_trades": settings.max_trades_per_day,
            "consecutive_losses": state.consecutive_losses, "high_water": state.high_water_equity,
            "drawdown_pct": round(limits.drawdown_pct(state, view.equity), 2),
            "daily_paused": state.daily_paused, "loss_paused": state.loss_paused,
            "drawdown_paused": state.drawdown_paused}


def write_public_snapshot(snap: dict, settings) -> None:
    """Saved for the WhatsApp webhook to read. Contains no credentials or login number."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    tmp = settings.data_dir / f"snapshot.{os.getpid()}.tmp"
    tmp.write_text(json.dumps(snap, default=str), encoding="utf-8")
    try:
        os.replace(tmp, settings.data_dir / "snapshot.json")
    except PermissionError:
        tmp.unlink(missing_ok=True)
