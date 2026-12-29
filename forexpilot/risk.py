"""Position sizing and risk limits. Signals only: nothing here can place an order."""
from __future__ import annotations

import math
from dataclasses import dataclass


@dataclass(frozen=True)
class SymbolSpec:
    """Broker metadata, read from MT5 at run time."""
    name: str
    digits: int
    point: float
    tick_size: float
    tick_value: float          # account-currency value of one tick for 1.00 lot (loss side)
    contract_size: float
    volume_min: float
    volume_max: float
    volume_step: float
    stops_level_points: int

    @property
    def pip(self) -> float:
        return self.point * 10 if self.digits in (3, 5) else self.point


@dataclass
class TradePlan:
    side: str
    entry: float
    stop_loss: float
    take_profit: float
    lot: float
    risk_usd: float
    reward_usd: float
    reward_risk: float
    stop_pips: float
    target_pips: float


class PlanRejected(ValueError):
    """The setup cannot be sized within the risk rules."""


def build_plan(side: str, bid: float, ask: float, atr: float, equity: float,
               spec: SymbolSpec, settings, loss_per_lot_check: float | None = None) -> TradePlan:
    """Size a proposed trade. Raises PlanRejected instead of ever exceeding the risk cap.

    `loss_per_lot_check` is an optional second estimate (MT5 order_calc_profit);
    the larger of the two is used.
    """
    if side not in ("BUY", "SELL"):
        raise PlanRejected("Unknown side")
    numbers = (bid, ask, atr, equity, spec.tick_size, spec.tick_value, spec.volume_step,
               spec.volume_min, spec.point)
    if not all(math.isfinite(x) and x > 0 for x in numbers) or ask < bid:
        raise PlanRejected("Invalid price, ATR, equity or symbol data")

    pip = spec.pip
    spread = ask - bid
    stop = max(atr * settings.atr_stop_multiplier,
               spec.stops_level_points * spec.point + spread + spec.point,
               settings.min_stop_pips * pip)
    stop = math.ceil(stop / spec.tick_size - 1e-9) * spec.tick_size

    value_per_price = spec.tick_value / spec.tick_size           # USD per 1.0 price move per lot
    commission_price = settings.commission_per_lot_usd / value_per_price
    cost = commission_price + settings.slippage_pips * pip
    rr = settings.min_reward_risk
    # Net reward (target - cost) must be at least rr x net risk (stop + cost).
    target = rr * (stop + cost) + cost
    target = math.ceil(target / spec.tick_size - 1e-9) * spec.tick_size

    loss_per_lot = (stop + settings.slippage_pips * pip) * value_per_price
    if loss_per_lot_check is not None and math.isfinite(loss_per_lot_check):
        loss_per_lot = max(loss_per_lot, abs(loss_per_lot_check) + settings.slippage_pips * pip * value_per_price)
    loss_per_lot += settings.commission_per_lot_usd

    budget = equity * settings.risk_per_trade_pct / 100
    steps = math.floor(budget / loss_per_lot / spec.volume_step + 1e-9)
    lot = round(min(steps * spec.volume_step, spec.volume_max), 8)
    if lot < spec.volume_min - 1e-12:
        raise PlanRejected(
            f"Minimum lot {spec.volume_min} would risk USD {spec.volume_min * loss_per_lot:.2f}, "
            f"above the cap of USD {budget:.2f}")

    entry = ask if side == "BUY" else bid
    sign = 1 if side == "BUY" else -1
    net_risk = stop + cost
    return TradePlan(
        side=side,
        entry=round(entry, spec.digits),
        stop_loss=round(entry - sign * stop, spec.digits),
        take_profit=round(entry + sign * target, spec.digits),
        lot=lot,
        risk_usd=round(lot * loss_per_lot, 2),
        reward_usd=round(lot * (target * value_per_price - settings.commission_per_lot_usd), 2),
        reward_risk=round((target - cost) / net_risk, 2),
        stop_pips=round(stop / pip, 1),
        target_pips=round(target / pip, 1),
    )
