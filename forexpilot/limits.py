"""Daily loss, drawdown, trade count and losing-streak rules."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from zoneinfo import ZoneInfo

from .state import RiskState

NAIROBI = ZoneInfo("Africa/Nairobi")


@dataclass(frozen=True)
class ClosedTrade:
    position_id: int
    closed_at: float     # unix UTC seconds
    net: float           # profit + commission + swap + fee


@dataclass(frozen=True)
class AccountView:
    equity: float
    floating: float                    # open profit/loss
    open_positions: int                # includes pending orders
    closed: tuple[ClosedTrade, ...]    # fully closed positions, oldest first
    opened_today: int                  # positions opened since Nairobi midnight


def day_key(now: datetime) -> str:
    return now.astimezone(NAIROBI).date().isoformat()


def day_start(now: datetime) -> datetime:
    return now.astimezone(NAIROBI).replace(hour=0, minute=0, second=0, microsecond=0)


def update_state(state: RiskState, view: AccountView, now: datetime, settings) -> RiskState:
    """Roll the day, absorb newly closed trades and latch any pause. Mutates and returns state."""
    today = day_key(now)
    if not state.tracking_since:
        state.tracking_since = day_start(now).timestamp()
        state.high_water_equity = max(settings.initial_reference_usd, view.equity)
    if state.day != today:
        if state.day and today < state.day:
            raise ValueError("PC clock moved backwards; check the date and time")
        state.day = today
        state.day_start_equity = view.equity
        state.day_loss_usd = 0.0
        state.daily_paused = False
        state.manual_trades_today = 0
        state.detected_trades_today = 0

    seen = set(state.seen_closed)
    for trade in view.closed:
        if trade.position_id in seen or trade.closed_at < state.tracking_since:
            continue
        state.seen_closed.append(trade.position_id)
        if trade.net < 0:
            state.consecutive_losses += 1
        elif trade.net > 0 and not state.loss_paused:
            state.consecutive_losses = 0
        if state.consecutive_losses >= settings.max_consecutive_losses:
            state.loss_paused = True
    # History is queried for a limited window, so a bounded memory is enough.
    state.seen_closed = state.seen_closed[-500:]
    state.detected_trades_today = max(state.detected_trades_today, view.opened_today)

    # Daily loss: take the WORSE of equity change and (realised today + floating).
    start_ts = day_start(now).timestamp()
    realised = sum(t.net for t in view.closed if t.closed_at >= start_ts)
    loss = max(0.0, state.day_start_equity - view.equity, -(realised + view.floating))
    state.day_loss_usd = round(max(state.day_loss_usd, loss), 2)
    if state.day_loss_usd >= daily_cap(settings) - 1e-9:
        state.daily_paused = True

    state.high_water_equity = max(state.high_water_equity, view.equity)
    if drawdown_pct(state, view.equity) >= settings.max_drawdown_pct - 1e-9:
        state.drawdown_paused = True
    return state


def daily_cap(settings) -> float:
    return settings.initial_reference_usd * settings.max_daily_loss_pct / 100


def drawdown_pct(state: RiskState, equity: float) -> float:
    if state.high_water_equity <= 0:
        return 0.0
    return max(0.0, (state.high_water_equity - equity) / state.high_water_equity * 100)


def block_reasons(state: RiskState, view: AccountView, settings, planned_risk: float = 0.0) -> list[str]:
    """Why new actionable signals are blocked. Existing positions are never touched."""
    reasons = []
    cap = daily_cap(settings)
    if state.daily_paused:
        reasons.append(f"Daily loss limit reached (USD {state.day_loss_usd:.2f} of {cap:.2f}); resets at Nairobi midnight")
    elif state.day_loss_usd + planned_risk > cap + 1e-9:
        reasons.append("This trade's risk would push today's loss past the daily limit")
    if view.open_positions >= settings.max_open_positions:
        reasons.append(f"{view.open_positions} position/order already open (maximum {settings.max_open_positions})")
    if state.trades_today >= settings.max_trades_per_day:
        reasons.append(f"Daily trade limit reached ({state.trades_today}/{settings.max_trades_per_day})")
    if state.loss_paused:
        reasons.append(f"Paused after {state.consecutive_losses} consecutive losses; review and acknowledge")
    if state.drawdown_paused:
        reasons.append("Account drawdown pause is active; review and acknowledge")
    return reasons
