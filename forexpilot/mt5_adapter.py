"""READ-ONLY MetaTrader 5 access.

Every MT5 call goes through ReadOnlyMT5, which only exposes reading and calculation
functions. Order functions cannot be reached through it.
"""
from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

import pandas as pd

from .limits import AccountView, ClosedTrade, day_start
from .risk import SymbolSpec

log = logging.getLogger(__name__)

H1_SECONDS, H4_SECONDS = 3600, 4 * 3600


class DataUnavailable(RuntimeError):
    """Data is missing, stale or inconsistent. The app must show NO TRADE."""


class ReadOnlyMT5:
    ALLOWED = frozenset({
        "initialize", "shutdown", "last_error", "terminal_info", "account_info", "symbol_select",
        "symbol_info", "symbol_info_tick", "copy_rates_from_pos", "positions_get", "orders_get",
        "history_deals_get", "order_calc_profit",
        "TIMEFRAME_H1", "TIMEFRAME_H4", "ACCOUNT_TRADE_MODE_DEMO", "SYMBOL_TRADE_MODE_FULL",
        "ORDER_TYPE_BUY", "ORDER_TYPE_SELL",
    })

    def __init__(self, module):
        self._module = module

    def __getattr__(self, name):
        if name not in self.ALLOWED:
            raise AttributeError(f"MT5 function {name!r} is blocked: this app is signals only")
        return getattr(self._module, name)


@dataclass
class MarketData:
    spec: SymbolSpec
    bid: float
    ask: float
    tick_time: datetime
    h1: pd.DataFrame          # completed candles, 'time' = candle OPEN in UTC
    h4: pd.DataFrame
    server: str
    common_dir: str | None
    equity: float


class MT5Adapter:
    def __init__(self, settings, module=None):
        if module is None:
            try:
                import MetaTrader5 as module  # type: ignore  # Windows only
            except ImportError as exc:
                raise DataUnavailable("MetaTrader5 package is not installed (Windows only)") from exc
        self.mt5 = ReadOnlyMT5(module)
        self.settings = settings

    def connect(self) -> None:
        """Attach to the already-running, already-logged-in terminal. No credentials are used."""
        if not self.mt5.initialize():
            raise DataUnavailable(f"Cannot connect to the MT5 terminal: {self.mt5.last_error()}")

    def close(self) -> None:
        self.mt5.shutdown()

    def _account(self):
        terminal = self.mt5.terminal_info()
        if terminal is None or not terminal.connected:
            raise DataUnavailable("MT5 terminal is not connected to the broker")
        account = self.mt5.account_info()
        if account is None:
            raise DataUnavailable("MT5 account information is unavailable")
        if account.trade_mode != self.mt5.ACCOUNT_TRADE_MODE_DEMO:
            raise DataUnavailable("This is NOT a demo account. ForexPilot only works on demo accounts")
        if account.currency != "USD":
            raise DataUnavailable(f"Account currency is {account.currency}, expected USD")
        if not account.equity > 0:
            raise DataUnavailable("Account equity is not available")
        return terminal, account

    def _spec(self) -> SymbolSpec:
        name = self.settings.symbol
        if not self.mt5.symbol_select(name, True):
            raise DataUnavailable(f"Symbol {name} cannot be selected in Market Watch")
        info = self.mt5.symbol_info(name)
        if info is None or info.name != name:
            raise DataUnavailable(f"Symbol {name} was not found")
        if info.trade_mode != self.mt5.SYMBOL_TRADE_MODE_FULL:
            raise DataUnavailable(f"{name} is not fully tradable right now")
        tick_value = getattr(info, "trade_tick_value_loss", 0) or info.trade_tick_value
        spec = SymbolSpec(name, info.digits, info.point, info.trade_tick_size, tick_value,
                          info.trade_contract_size, info.volume_min, info.volume_max,
                          info.volume_step, info.trade_stops_level)
        positive = (spec.point, spec.tick_size, spec.tick_value, spec.contract_size,
                    spec.volume_min, spec.volume_max, spec.volume_step)
        if spec.digits != 5 and spec.digits != 4 or not all(v > 0 for v in positive):
            raise DataUnavailable("Symbol metadata is invalid")
        return spec

    def candles(self, timeframe: int, seconds: int, count: int, now: datetime) -> pd.DataFrame:
        """Completed candles only, converted from broker server time to UTC."""
        rates = self.mt5.copy_rates_from_pos(self.settings.symbol, timeframe, 0, count + 1)
        if rates is None or len(rates) == 0:
            raise DataUnavailable("No candle data returned by MT5")
        df = pd.DataFrame(rates)
        offset = int(self.settings.broker_utc_offset_hours * 3600)
        stamps = df["time"].astype("int64") - offset
        df = df[stamps + seconds <= now.timestamp()].copy()
        df["time"] = pd.to_datetime(stamps[df.index], unit="s", utc=True)
        return df.reset_index(drop=True)

    @staticmethod
    def validate_candles(df: pd.DataFrame, seconds: int, offset_hours: float, now: datetime, label: str) -> None:
        if len(df) < 200:
            raise DataUnavailable(f"Not enough {label} history (open the chart in MT5 and scroll back)")
        if not df["time"].is_monotonic_increasing or df["time"].duplicated().any():
            raise DataUnavailable(f"{label} candles are out of order")
        o, h, l, c = df["open"], df["high"], df["low"], df["close"]
        if df[["open", "high", "low", "close"]].isna().any().any() or (l <= 0).any() \
                or (h < pd.concat([o, c], axis=1).max(axis=1)).any() \
                or (l > pd.concat([o, c], axis=1).min(axis=1)).any():
            raise DataUnavailable(f"{label} candles contain impossible prices")
        offset = int(offset_hours * 3600)
        opens = df["time"].map(lambda t: int(t.timestamp()))
        if ((opens + offset) % seconds != 0).any():
            raise DataUnavailable(f"{label} candle times are not aligned; check FP_BROKER_UTC_OFFSET_HOURS")
        expected = ((int(now.timestamp()) + offset) // seconds) * seconds - seconds - offset
        if int(opens.iloc[-1]) != expected:
            raise DataUnavailable(f"Latest completed {label} candle is missing or stale")
        # A gap inside the recent candles is only acceptable across a weekend.
        recent = df["time"].iloc[-24:].reset_index(drop=True)
        for a, b in zip(recent, recent.iloc[1:]):
            if (b - a).total_seconds() > seconds and not (a.weekday() >= 4 and b.weekday() in (6, 0)):
                raise DataUnavailable(f"Gap in recent {label} candles")

    def market_data(self, now: datetime) -> MarketData:
        terminal, account = self._account()
        spec = self._spec()
        tick = self.mt5.symbol_info_tick(self.settings.symbol)
        if tick is None or not (tick.bid > 0 and tick.ask >= tick.bid):
            raise DataUnavailable("No valid current price")
        offset = self.settings.broker_utc_offset_hours * 3600
        tick_time = datetime.fromtimestamp(tick.time - offset, tz=timezone.utc)
        age = (now - tick_time).total_seconds()
        if age > self.settings.max_tick_age_seconds:
            raise DataUnavailable(f"Price is stale ({age:.0f}s old): market closed or connection lost")
        if age < -self.settings.max_tick_age_seconds:
            raise DataUnavailable("Price time is in the future: check PC clock and broker UTC offset")
        h1 = self.candles(self.mt5.TIMEFRAME_H1, H1_SECONDS, 600, now)
        h4 = self.candles(self.mt5.TIMEFRAME_H4, H4_SECONDS, 400, now)
        hours = self.settings.broker_utc_offset_hours
        self.validate_candles(h1, H1_SECONDS, hours, now, "H1")
        self.validate_candles(h4, H4_SECONDS, hours, now, "H4")
        return MarketData(spec, tick.bid, tick.ask, tick_time, h1, h4, account.server,
                          getattr(terminal, "commondata_path", None), account.equity)

    def account_view(self, now: datetime) -> AccountView:
        """Equity, open exposure and recently closed trades (read only)."""
        _, account = self._account()
        positions = self.mt5.positions_get()
        orders = self.mt5.orders_get()
        offset = timedelta(hours=self.settings.broker_utc_offset_hours)
        deals = self.mt5.history_deals_get(now - timedelta(days=90), now + timedelta(days=2) + offset)
        if positions is None or orders is None or deals is None:
            raise DataUnavailable("MT5 positions or history are unavailable")

        open_ids = {p.identifier for p in positions}
        by_position: dict[int, list] = {}
        for d in deals:
            if d.type in (0, 1) and d.position_id:          # buy/sell deals only
                by_position.setdefault(d.position_id, []).append(d)
        offset_s = offset.total_seconds()
        midnight = day_start(now).timestamp()
        closed, opened_today = [], 0
        for pid, group in by_position.items():
            entries = [d for d in group if d.entry == 0]
            exits = [d for d in group if d.entry in (1, 2, 3)]
            if entries and min(d.time for d in entries) - offset_s >= midnight:
                opened_today += 1
            if exits and pid not in open_ids:
                net = sum(d.profit + d.commission + d.swap + getattr(d, "fee", 0.0) for d in group)
                closed.append(ClosedTrade(pid, max(d.time for d in exits) - offset_s, net))
        closed.sort(key=lambda t: t.closed_at)
        floating = sum(p.profit + p.swap for p in positions)
        return AccountView(account.equity, floating, len(positions) + len(orders), tuple(closed), opened_today)

    def loss_per_lot(self, side: str, entry: float, stop: float) -> float:
        """Broker-side estimate of the loss for 1.00 lot. Calculation only."""
        kind = self.mt5.ORDER_TYPE_BUY if side == "BUY" else self.mt5.ORDER_TYPE_SELL
        value = self.mt5.order_calc_profit(kind, self.settings.symbol, 1.0, entry, stop)
        if value is None or value >= 0:
            raise DataUnavailable("MT5 could not verify the loss at the stop level")
        return abs(value)
