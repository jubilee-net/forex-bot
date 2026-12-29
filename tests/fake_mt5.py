"""A stand-in for the MetaTrader5 module, used ONLY by tests."""
from datetime import datetime, timezone
from types import SimpleNamespace as NS

import numpy as np

# Monday 11 Jan 2027, 14:30 UTC: London and New York both open.
NOW = datetime(2027, 1, 11, 14, 30, tzinfo=timezone.utc)


def rates(seconds, count, now=NOW, step=0.0001, forming=True):
    """Gently rising candles (no weekend gaps inside the last 24)."""
    last_open = int(now.timestamp()) // seconds * seconds - (0 if forming else seconds)
    dtype = [("time", "i8"), ("open", "f8"), ("high", "f8"), ("low", "f8"), ("close", "f8"),
             ("tick_volume", "i8"), ("spread", "i4")]
    out = np.zeros(count, dtype=dtype)
    for i in range(count):
        wave = 0.0006 * np.sin(i / 2)
        o = 1.05 + i * step + wave
        c = o + step
        out[i] = (last_open - (count - 1 - i) * seconds, o, c + 0.0002, o - 0.0002, c, 100, 8)
    return out


class FakeMT5:
    TIMEFRAME_H1, TIMEFRAME_H4 = 1, 4
    ACCOUNT_TRADE_MODE_DEMO, SYMBOL_TRADE_MODE_FULL = 0, 4
    ORDER_TYPE_BUY, ORDER_TYPE_SELL = 0, 1

    def __init__(self, now=NOW):
        self.now = now
        self.trade_mode, self.currency, self.equity = 0, "USD", 10_000.0
        self.tick_age, self.spread = 1, 0.00008
        self.positions, self.orders, self.deals = [], [], []
        self.common = "/nonexistent"

    def initialize(self): return True
    def shutdown(self): pass
    def last_error(self): return (0, "ok")
    def order_send(self, *_): raise AssertionError("order_send must never be called")
    def terminal_info(self): return NS(connected=True, commondata_path=self.common)
    def account_info(self):
        return NS(trade_mode=self.trade_mode, currency=self.currency, equity=self.equity,
                  server="Exness-MT5Trial", login=999999)
    def symbol_select(self, *_): return True
    def symbol_info(self, name):
        return NS(name=name, digits=5, point=0.00001, trade_tick_size=0.00001, trade_tick_value=1.0,
                  trade_tick_value_loss=1.0, trade_contract_size=100000.0, volume_min=0.01,
                  volume_max=200.0, volume_step=0.01, trade_stops_level=0, trade_mode=4)
    def _last_close(self):
        r = self.copy_rates_from_pos("EURUSDm", 1, 0, 601)
        return float(r["close"][-2])
    def symbol_info_tick(self, _):
        bid = round(self._last_close(), 5)
        return NS(time=int(self.now.timestamp()) - self.tick_age, bid=bid, ask=bid + self.spread)
    def copy_rates_from_pos(self, symbol, timeframe, start, count):
        return rates(3600 if timeframe == 1 else 4 * 3600, count, self.now)
    def positions_get(self): return tuple(self.positions)
    def orders_get(self): return tuple(self.orders)
    def history_deals_get(self, *_): return tuple(self.deals)
    def order_calc_profit(self, kind, symbol, volume, entry, exit_):
        move = exit_ - entry if kind == 0 else entry - exit_
        return move * 100000 * volume
