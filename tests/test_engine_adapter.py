from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace as NS

import pytest

from forexpilot import engine
from forexpilot.mt5_adapter import DataUnavailable, MT5Adapter, ReadOnlyMT5
from forexpilot.strategy import Decision

from .fake_mt5 import NOW, FakeMT5
from .test_sessions_news import write


@pytest.fixture
def ready(settings, tmp_path, monkeypatch):
    cal = tmp_path / "cal.csv"
    write(cal, NOW, [])
    settings = replace(settings, news_file=str(cal))
    fake = FakeMT5()
    monkeypatch.setattr(engine, "evaluate", lambda *a: Decision(side="BUY", score=85))
    return settings, fake, MT5Adapter(settings, fake)


def cycle(ready, now=NOW):
    settings, _, adapter = ready
    return engine.run_cycle(adapter, settings, now)


def test_signal_when_everything_passes(ready):
    snap = cycle(ready)
    assert snap["status"] == "SIGNAL", snap["blocks"]
    assert snap["plan"]["risk_usd"] <= 25


def test_one_signal_per_candle(ready):
    first, second = cycle(ready), cycle(ready)
    assert first["signal"]["candle"] == second["signal"]["candle"]
    assert first["plan"] == second["plan"]


def test_signal_invalidated_is_not_reissued(ready):
    cycle(ready)
    ready[1].spread = 0.0004
    assert cycle(ready)["status"] == "BLOCKED"
    ready[1].spread = 0.00008
    snap = cycle(ready)
    assert snap["status"] == "NO TRADE" and not snap["signal"]["active"]


def test_signal_expires(ready):
    snap = cycle(ready)
    expires = engine.datetime.fromisoformat(snap["signal"]["expires"])
    assert expires == NOW.replace(minute=0) + timedelta(hours=1)


@pytest.mark.parametrize("attr,value,text", [
    ("spread", 0.00021, "Spread"), ("tick_age", 120, "stale"), ("trade_mode", 2, "NOT a demo"),
    ("currency", "KES", "currency"),
])
def test_safety_blocks(ready, attr, value, text):
    setattr(ready[1], attr, value)
    snap = cycle(ready)
    assert snap["side"] == "NO TRADE" and snap["plan"] is None
    assert any(text in b for b in snap["blocks"]), snap["blocks"]


def test_minimum_lot_too_risky_is_rejected(ready):
    settings, fake, adapter = ready
    wide = replace(settings, min_stop_pips=3000.0)
    snap = engine.run_cycle(adapter, wide, NOW)
    assert snap["plan"] is None and any("Minimum lot" in b for b in snap["blocks"]), snap["blocks"]


def test_open_position_blocks_and_is_untouched(ready):
    ready[1].positions = [NS(identifier=5, profit=1.0, swap=0.0)]
    snap = cycle(ready)
    assert snap["status"] == "BLOCKED" and len(ready[1].positions) == 1


def test_no_mt5(settings):
    assert engine.run_cycle(None, settings, NOW)["status"] == "DATA UNAVAILABLE"


def test_history_is_turned_into_closed_trades(ready):
    fake, adapter = ready[1], ready[2]
    t = int(NOW.timestamp()) - 3600
    deal = lambda entry, profit: NS(type=0, position_id=9, entry=entry, time=t, profit=profit,
                                    commission=-0.5, swap=0.0, fee=0.0)
    fake.deals = [deal(0, 0.0), deal(1, -12.0), NS(type=2, position_id=0)]
    view = adapter.account_view(NOW)
    assert view.opened_today == 1 and view.closed[0].net == -13.0


def test_h1_h4_completed_and_aligned(ready):
    md = ready[2].market_data(NOW)
    assert md.h1["time"].iloc[-1] == NOW.replace(hour=13, minute=0)
    assert md.h4["time"].iloc[-1] == NOW.replace(hour=8, minute=0)


def test_wrong_offset_fails(ready):
    settings, fake, _ = ready
    with pytest.raises(DataUnavailable):
        MT5Adapter(replace(settings, broker_utc_offset_hours=3), fake).market_data(NOW)


def test_order_functions_are_unreachable():
    with pytest.raises(AttributeError):
        ReadOnlyMT5(FakeMT5()).order_send


def test_source_contains_no_order_calls():
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent
    for path in [*root.glob("forexpilot/*.py"), root / "dashboard.py"]:
        assert "order_send" not in path.read_text(encoding="utf-8"), path
    mql = (root / "mql5" / "ForexPilotCalendar.mq5").read_text(encoding="utf-8")
    assert "OrderSend" not in mql and "CTrade" not in mql
