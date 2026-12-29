import math
from dataclasses import replace

import pytest

from forexpilot.config import ConfigError, Settings
from forexpilot.risk import PlanRejected, build_plan
from forexpilot.strategy import evaluate


def rows(trend, **last):
    import pandas as pd
    up = trend == "up"
    base = dict(open=1.1, high=1.101, low=1.099, close=1.1005 if up else 1.0995,
                ema20=1.1002 if up else 1.0998, ema50=1.1 , rsi=60 if up else 40,
                macd_hist=0.001 if up else -0.001, stoch_k=60 if up else 40,
                stoch_d=50, atr=0.001)
    df = pd.DataFrame([base] * 60)
    for key, value in last.items():
        df.loc[59, key] = value
    return df


def test_buy_and_sell():
    assert evaluate(rows("up"), rows("up")).side == "BUY"
    assert evaluate(rows("down"), rows("down")).side == "SELL"


def test_h4_is_a_filter_not_a_trigger():
    weak = rows("up", ema20=1.0999, macd_hist=-1, rsi=45, stoch_k=40)
    assert evaluate(weak, rows("up")).side == "NO TRADE"


def test_momentum_alone_is_one_confirmation():
    h1 = rows("up", ema20=1.0999)
    d = evaluate(h1, rows("up"))
    assert d.side == "NO TRADE" and d.score == 60


def test_stretched_rsi_vetoes():
    assert evaluate(rows("up", rsi=75), rows("up")).side == "NO TRADE"


def test_short_history_is_no_trade():
    assert evaluate(rows("up").iloc[:10], rows("up")).side == "NO TRADE"


def test_lot_size_respects_risk_cap(settings, spec):
    plan = build_plan("BUY", 1.10000, 1.10008, 0.0010, 10_000, spec, settings)
    # stop 15 pips + 0.2 slippage = USD 152 per lot; budget USD 25 -> 0.16 lot
    assert plan.lot == 0.16
    assert plan.risk_usd <= 25
    assert plan.reward_risk >= 2
    assert plan.stop_loss == pytest.approx(1.09858) and plan.entry == 1.10008


def test_sell_levels_are_mirrored(settings, spec):
    plan = build_plan("SELL", 1.10000, 1.10008, 0.0010, 10_000, spec, settings)
    assert plan.take_profit < plan.entry < plan.stop_loss


def test_commission_reduces_lot_and_widens_target(settings, spec):
    free = build_plan("BUY", 1.1, 1.10008, 0.001, 10_000, spec, settings)
    paid = build_plan("BUY", 1.1, 1.10008, 0.001, 10_000, spec, replace(settings, commission_per_lot_usd=7))
    assert paid.lot < free.lot and paid.target_pips > free.target_pips and paid.risk_usd <= 25


def test_broker_estimate_used_when_worse(settings, spec):
    plan = build_plan("BUY", 1.1, 1.10008, 0.001, 10_000, spec, settings, loss_per_lot_check=300)
    assert plan.lot == 0.08


def test_minimum_lot_above_cap_is_rejected(settings, spec):
    with pytest.raises(PlanRejected):
        build_plan("BUY", 1.1, 1.10008, 0.001, 500, spec, settings)


def test_stop_level_respected(settings, spec):
    plan = build_plan("BUY", 1.1, 1.10008, 0.0001, 10_000, replace(spec, stops_level_points=200), settings)
    assert (1.1 - plan.stop_loss) > 200 * spec.point


def test_bad_data_rejected(settings, spec):
    with pytest.raises(PlanRejected):
        build_plan("BUY", 1.1, 1.10008, math.nan, 10_000, spec, settings)


@pytest.mark.parametrize("change", [
    {"risk_per_trade_pct": 1.0}, {"max_spread_pips": 5}, {"min_reward_risk": 1.5},
    {"max_trades_per_day": 3}, {"max_open_positions": 2}, {"news_blackout_minutes": 10},
    {"max_daily_loss_pct": float("nan")},
])
def test_limits_cannot_be_loosened(change):
    with pytest.raises(ConfigError):
        Settings(**change).validate()
