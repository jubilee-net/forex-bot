import json
from datetime import datetime, timedelta, timezone

import pytest

from forexpilot import limits
from forexpilot.cli import acknowledge
from forexpilot.limits import AccountView, ClosedTrade
from forexpilot.state import RiskState, StateError, StateStore

T0 = datetime(2027, 1, 11, 9, 0, tzinfo=timezone.utc)


def view(equity=10_000, floating=0, open_positions=0, closed=(), opened=0):
    return AccountView(equity, floating, open_positions, tuple(closed), opened)


def trade(i, net, when=T0):
    return ClosedTrade(i, when.timestamp(), net)


def run(state, v, settings, now=T0):
    return limits.update_state(state, v, now, settings)


def test_daily_loss_includes_floating(settings):
    s = run(RiskState(), view(), settings)
    run(s, view(equity=9_899, floating=-101), settings)
    assert s.daily_paused and s.day_loss_usd == 101


def test_daily_loss_from_history_even_if_app_started_late(settings):
    s = run(RiskState(), view(equity=9_880, closed=[trade(1, -120)]), settings)
    assert s.daily_paused


def test_daily_pause_latches_then_resets_at_nairobi_midnight(settings):
    s = run(RiskState(), view(), settings)
    run(s, view(equity=9_900), settings)
    run(s, view(equity=10_000), settings)
    assert s.daily_paused
    run(s, view(), settings, datetime(2027, 1, 11, 20, 59, tzinfo=timezone.utc))
    assert s.daily_paused
    run(s, view(), settings, datetime(2027, 1, 11, 21, 0, tzinfo=timezone.utc))   # 00:00 EAT
    assert not s.daily_paused and s.day == "2027-01-12"


def test_two_losses_pause_and_stay_paused_next_day(settings):
    s = run(RiskState(), view(), settings)
    run(s, view(closed=[trade(1, -10), trade(2, -10)]), settings)
    run(s, view(closed=[trade(1, -10), trade(2, -10), trade(3, 50)]), settings)
    run(s, view(), settings, T0 + timedelta(days=1))
    assert s.loss_paused


def test_win_breaks_streak_and_trade_counted_once(settings):
    s = run(RiskState(), view(), settings)
    for _ in range(3):
        run(s, view(closed=[trade(1, -10)]), settings)
    assert s.consecutive_losses == 1
    run(s, view(closed=[trade(1, -10), trade(2, 20)]), settings)
    assert s.consecutive_losses == 0


def test_drawdown_pause(settings):
    s = run(RiskState(), view(equity=10_400), settings)
    run(s, view(equity=9_880), settings, T0 + timedelta(days=1))
    assert s.drawdown_paused
    assert any("drawdown" in r for r in limits.block_reasons(s, view(), settings))


def test_trade_limit_and_open_position(settings):
    s = run(RiskState(), view(opened=2), settings)
    reasons = " ".join(limits.block_reasons(s, view(open_positions=1), settings))
    assert "Daily trade limit" in reasons and "already open" in reasons


def test_clock_backwards_fails_closed(settings):
    s = run(RiskState(), view(), settings)
    with pytest.raises(ValueError):
        run(s, view(), settings, T0 - timedelta(days=2))


def test_state_persists_and_detects_tampering(tmp_path):
    store = StateStore(tmp_path)
    store.save(RiskState(consecutive_losses=2, loss_paused=True))
    assert StateStore(tmp_path).load().loss_paused
    doc = json.loads(store.path.read_text())
    doc["state"]["loss_paused"] = False
    store.path.write_text(json.dumps(doc))
    with pytest.raises(StateError):
        store.load()


@pytest.mark.parametrize("damage", ["garbage", "delete_state", "delete_key"])
def test_damaged_state_is_never_silently_reset(tmp_path, damage):
    store = StateStore(tmp_path)
    store.save(RiskState())
    if damage == "garbage":
        store.path.write_text("{oops")
    elif damage == "delete_state":
        store.path.unlink()
    else:
        store.key_path.unlink()
    with pytest.raises(StateError):
        store.load()


def test_manual_acknowledge(settings):
    StateStore(settings.data_dir).save(RiskState(loss_paused=True, consecutive_losses=2))
    acknowledge(settings, "losses")
    assert not StateStore(settings.data_dir).load().loss_paused
