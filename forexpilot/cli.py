"""Command line tools: python -m forexpilot.cli <command>"""
from __future__ import annotations

import argparse
import json
import logging
import sys
import time
from datetime import datetime, timezone

import pandas as pd

from . import assistant, limits, news, whatsapp
from .backtest import report, resample_h4, run_backtest
from .config import ConfigError, load_settings
from .engine import run_cycle, write_public_snapshot
from .mt5_adapter import DataUnavailable, MT5Adapter
from .risk import SymbolSpec
from .state import RiskState, StateError, StateStore


def connect(settings):
    adapter = MT5Adapter(settings)
    adapter.connect()
    return adapter


def cmd_check(settings, args) -> int:
    adapter = connect(settings)
    try:
        now = datetime.now(timezone.utc)
        md = adapter.market_data(now)
        print(f"OK  demo account on server {md.server}")
        print(f"OK  {md.spec}")
        print(f"OK  bid {md.bid} ask {md.ask} spread {(md.ask - md.bid) / md.spec.pip:.2f} pips")
        print(f"OK  last completed H1 {md.h1['time'].iloc[-1]}  H4 {md.h4['time'].iloc[-1]}")
        print(news.check_news(now, settings, md.common_dir).message)
    finally:
        adapter.close()
    return 0


def cmd_export(settings, args) -> int:
    adapter = connect(settings)
    try:
        now = datetime.now(timezone.utc)
        _, _account = adapter._account()
        spec = adapter._spec()
        df = adapter.candles(adapter.mt5.TIMEFRAME_H1, 3600, args.bars, now)
        settings.data_dir.mkdir(parents=True, exist_ok=True)
        cols = [c for c in ("time", "open", "high", "low", "close", "tick_volume", "spread") if c in df]
        df[cols].to_csv(settings.data_dir / "eurusd_h1.csv", index=False)
        (settings.data_dir / "symbol_spec.json").write_text(json.dumps(spec.__dict__, indent=2))
        print(f"Saved {len(df)} H1 candles to {settings.data_dir / 'eurusd_h1.csv'}")
    finally:
        adapter.close()
    return 0


def cmd_backtest(settings, args) -> int:
    h1 = pd.read_csv(settings.data_dir / "eurusd_h1.csv")
    h1["time"] = pd.to_datetime(h1["time"], utc=True)
    if h1["time"].duplicated().any() or not h1["time"].is_monotonic_increasing:
        raise DataUnavailable("History file is not in clean chronological order")
    spec = SymbolSpec(**json.loads((settings.data_dir / "symbol_spec.json").read_text()))
    events = None
    if args.news:
        _, events = news.read_calendar(args.news)
    result = run_backtest(h1, resample_h4(h1, settings.broker_utc_offset_hours), spec, settings,
                          events, args.spread, args.ignore_drawdown_pause)
    out = report(result)
    (settings.data_dir / "backtest_report.json").write_text(json.dumps(out, indent=2))
    pd.DataFrame(result.equity, columns=["time", "equity"]).to_csv(
        settings.data_dir / "backtest_equity.csv", index=False)
    print(json.dumps({k: v for k, v in out.items() if k != "trade_list"}, indent=2))
    return 0


def _alerts(snap: dict, memory: dict) -> list[str]:
    """Messages for things that CHANGED since the last cycle."""
    out = []
    connected = snap.get("market") is not None
    if memory.get("connected") != connected:
        out.append("ForexPilot: MT5 data connected" if connected
                   else "ForexPilot: data unavailable - " + "; ".join(snap["blocks"][:2]))
        memory["connected"] = connected
    signal = snap.get("signal") or {}
    if snap["status"] == "SIGNAL" and memory.get("signal") != signal.get("candle"):
        out.append(assistant.explain(snap))
        memory["signal"] = signal.get("candle")
    risk = snap.get("risk") or {}
    paused = tuple(k for k in ("daily_paused", "loss_paused", "drawdown_paused") if risk.get(k))
    if paused and memory.get("paused") != paused:
        out.append("ForexPilot RISK PAUSE: " + ", ".join(paused) + ". Open positions are not touched.")
    memory["paused"] = paused
    message = (snap.get("news") or {}).get("message", "")
    if message.startswith("News blackout") and memory.get("news") != message:
        out.append("ForexPilot: " + message)
        memory["news"] = message
    local = datetime.now(limits.NAIROBI)
    if local.hour >= 21 and risk and memory.get("report") != local.date():
        out.append("ForexPilot daily report: " + assistant.risk_text(snap))
        memory["report"] = local.date()
    return out


def cmd_monitor(settings, args) -> int:
    """Visible foreground loop. Press Ctrl+C to stop."""
    cfg = whatsapp.WhatsAppConfig.from_env()
    memory: dict = {}
    adapter = None
    print("DEMO / SIGNALS ONLY monitor. No orders are ever placed. Ctrl+C to stop.")
    print("WhatsApp alerts:", "on" if cfg.can_send else "off (not configured)")
    while True:
        try:
            if adapter is None:
                adapter = connect(settings)
        except DataUnavailable as exc:
            print(exc)
        snap = run_cycle(adapter, settings)
        write_public_snapshot(snap, settings)
        print(f"{datetime.now(limits.NAIROBI):%H:%M:%S} {snap['status']}: {'; '.join(snap['blocks'][:3])}")
        for message in _alerts(snap, memory):
            print(message)
            whatsapp.send(cfg, message)
        if snap.get("market") is None:
            adapter = None
        time.sleep(args.seconds)


def _change_state(settings, change) -> None:
    store = StateStore(settings.data_dir)
    with store.locked():
        state = store.load()
        change(state)
        store.save(state)


def acknowledge(settings, what: str, equity: float | None = None) -> None:
    def change(s: RiskState):
        if what == "losses":
            s.loss_paused, s.consecutive_losses = False, 0
        elif what == "drawdown":
            if equity is None:
                raise StateError("Current equity is needed to reset the drawdown baseline")
            s.drawdown_paused, s.high_water_equity = False, equity
    _change_state(settings, change)


def record_trade(settings) -> str:
    """User confirms they opened the current signal by hand."""
    done = {}

    def change(s: RiskState):
        if not s.signal or s.signal.get("recorded"):
            done["msg"] = "No unrecorded signal to confirm"
            return
        s.signal["recorded"] = True
        s.manual_trades_today += 1
        done["msg"] = f"Recorded. Trades today: {s.trades_today}"
    _change_state(settings, change)
    return done["msg"]


def cmd_ack(settings, args) -> int:
    what = "losses" if args.command == "ack-losses" else "drawdown"
    if input(f"Type REVIEWED to clear the {what} pause: ").strip() != "REVIEWED":
        print("Cancelled")
        return 1
    equity = None
    if what == "drawdown":
        adapter = connect(settings)
        equity = adapter.account_view(datetime.now(timezone.utc)).equity
        adapter.close()
    acknowledge(settings, what, equity)
    print("Pause cleared")
    return 0


def cmd_reset(settings, args) -> int:
    print("This archives the risk state. Use only after checking your MT5 history yourself.")
    if input("Type RESET-RISK-STATE to continue: ").strip() != "RESET-RISK-STATE":
        print("Cancelled")
        return 1
    store = StateStore(settings.data_dir)
    with store.locked():
        store.archive()
    print("Archived. A new state is created on the next run.")
    return 0


def cmd_webhook(settings, args) -> int:
    import uvicorn
    app = whatsapp.create_app(whatsapp.WhatsAppConfig.from_env(), settings.data_dir / "snapshot.json")
    uvicorn.run(app, host="127.0.0.1", port=args.port, access_log=False)
    return 0


def cmd_send_test(settings, args) -> int:
    ok = whatsapp.send(whatsapp.WhatsAppConfig.from_env(), "ForexPilot test message (demo, signals only)")
    print("Meta accepted the message" if ok else "Not sent: check WhatsApp settings and the log above")
    return 0 if ok else 1


def main(argv=None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    parser = argparse.ArgumentParser(prog="forexpilot", description="DEMO / SIGNALS ONLY")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("check").set_defaults(func=cmd_check)
    p = sub.add_parser("export-data")
    p.add_argument("--bars", type=int, default=20000)
    p.set_defaults(func=cmd_export)
    p = sub.add_parser("backtest")
    p.add_argument("--news", help="historical calendar CSV")
    p.add_argument("--spread", type=float, default=1.0, help="minimum spread in pips")
    p.add_argument("--ignore-drawdown-pause", action="store_true")
    p.set_defaults(func=cmd_backtest)
    p = sub.add_parser("monitor")
    p.add_argument("--seconds", type=int, default=30)
    p.set_defaults(func=cmd_monitor)
    sub.add_parser("record-trade").set_defaults(func=lambda s, a: print(record_trade(s)) or 0)
    sub.add_parser("ack-losses").set_defaults(func=cmd_ack)
    sub.add_parser("ack-drawdown").set_defaults(func=cmd_ack)
    sub.add_parser("reset-state").set_defaults(func=cmd_reset)
    p = sub.add_parser("webhook")
    p.add_argument("--port", type=int, default=8000)
    p.set_defaults(func=cmd_webhook)
    sub.add_parser("send-test").set_defaults(func=cmd_send_test)
    args = parser.parse_args(argv)
    try:
        return args.func(load_settings(), args)
    except KeyboardInterrupt:
        print("Stopped")
        return 0
    except (ConfigError, DataUnavailable, StateError, FileNotFoundError, ValueError, RuntimeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
