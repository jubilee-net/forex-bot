"""Streamlit dashboard: python -m streamlit run dashboard.py"""
from __future__ import annotations

import json
from datetime import datetime, timezone

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from forexpilot import assistant, cli
from forexpilot.config import ConfigError, load_settings
from forexpilot.engine import run_cycle, write_public_snapshot
from forexpilot.indicators import add_indicators
from forexpilot.limits import NAIROBI
from forexpilot.mt5_adapter import DataUnavailable, MT5Adapter
from forexpilot.state import StateError

st.set_page_config(page_title="ForexPilot AI", layout="wide")


def local(iso: str) -> str:
    return datetime.fromisoformat(iso).astimezone(NAIROBI).strftime("%a %d %b %H:%M:%S EAT")


def chart(df: pd.DataFrame, title: str):
    d = add_indicators(df).tail(150)
    x = d["time"].dt.tz_convert("Africa/Nairobi")
    fig = go.Figure(go.Candlestick(x=x, open=d["open"], high=d["high"], low=d["low"], close=d["close"], name="Price"))
    for col in ("ema20", "ema50"):
        fig.add_trace(go.Scatter(x=x, y=d[col], name=col.upper(), line={"width": 1.3}))
    fig.update_layout(title=title, height=420, xaxis_rangeslider_visible=False,
                      margin={"l": 10, "r": 10, "t": 40, "b": 10})
    fig.update_xaxes(rangebreaks=[{"bounds": ["sat", "mon"]}])
    return fig


try:
    settings = load_settings()
except ConfigError as exc:
    st.error(f"Unsafe or invalid configuration: {exc}")
    st.stop()


@st.cache_resource
def get_adapter():
    adapter = MT5Adapter(settings)
    adapter.connect()          # raises, so a failed connection is not cached
    return adapter


st.title("ForexPilot AI")
st.error("DEMO / SIGNALS ONLY - this app never places, changes or closes orders.")


def show_risk(r: dict) -> None:
    c = st.columns(3)
    c[0].metric("Equity (USD)", f"{r['equity']:.2f}")
    c[1].metric("Daily loss (USD)", f"{r['daily_loss']:.2f} / {r['daily_cap']:.2f}")
    c[2].metric("Open positions + orders", f"{r['open_positions']} / {settings.max_open_positions}")
    c = st.columns(3)
    c[0].metric("Trades today", f"{r['trades_today']} / {r['max_trades']}")
    c[1].metric("Consecutive losses", r["consecutive_losses"])
    c[2].metric("Drawdown", f"{r['drawdown_pct']}% / {settings.max_drawdown_pct}%")
    st.caption(f"Drawdown baseline (high-water equity): USD {r['high_water']:.2f}. "
               f"Day {r['day']} (Nairobi), starting equity USD {r['day_start_equity']:.2f}. "
               "Daily loss includes floating profit/loss.")
    for flag, what, label in ((r["loss_paused"], "losses", "losing-streak"),
                              (r["drawdown_paused"], "drawdown", "drawdown")):
        if flag:
            st.error(f"The {label} pause is active.")
            typed = st.text_input(f"Type REVIEWED to clear the {label} pause", key=f"ack_{what}")
            if st.button(f"Clear {label} pause", key=f"btn_{what}"):
                if typed == "REVIEWED":
                    try:
                        cli.acknowledge(settings, what, r["equity"])
                        st.success("Cleared")
                    except StateError as exc:
                        st.error(str(exc))
                else:
                    st.warning("Type REVIEWED first")


@st.fragment(run_every=15)
def live():
    try:
        adapter = get_adapter()
    except DataUnavailable as exc:
        adapter = None
        st.warning(str(exc))
    snap = run_cycle(adapter, settings)
    write_public_snapshot(snap, settings)
    if adapter is not None and snap["market"] is None:
        get_adapter.clear()

    m = snap["market"]
    cols = st.columns(5)
    cols[0].metric("MT5", "Connected" if m else "Unavailable")
    cols[1].metric("Bid", f"{m['bid']:.5f}" if m else "-")
    cols[2].metric("Ask", f"{m['ask']:.5f}" if m else "-")
    cols[3].metric("Spread (pips)", m["spread_pips"] if m else "-")
    cols[4].metric("Sessions", ", ".join(snap["sessions"]) or "None")
    if m:
        st.caption(f"Server: {m['server']} | Last price: {local(m['tick_time'])}")

    signal_tab, chart_tab, risk_tab, learn_tab, test_tab = st.tabs(
        ["Signal", "Charts", "Risk", "Learn", "Backtest"])

    with signal_tab:
        if snap["status"] == "SIGNAL":
            st.success(f"{snap['side']} - demo proposal")
        else:
            st.info(f"NO TRADE ({snap['status']})")
        for b in snap["blocks"]:
            st.warning(b)
        p, sig = snap["plan"], snap["signal"]
        if p:
            a = st.columns(4)
            a[0].metric("Entry", p["entry"])
            a[1].metric("Stop-loss", p["stop_loss"], f"{p['stop_pips']} pips", delta_color="off")
            a[2].metric("Take-profit", p["take_profit"], f"{p['target_pips']} pips", delta_color="off")
            a[3].metric("Lot", p["lot"])
            b = st.columns(3)
            b[0].metric("Risk (USD)", p["risk_usd"])
            b[1].metric("Target (USD)", p["reward_usd"])
            b[2].metric("Net reward:risk", f"{p['reward_risk']}:1")
            st.caption("Estimates only. Slippage and gaps can make a real loss larger. "
                       f"Expires {local(sig['expires'])}.")
        if sig and sig.get("active") and not sig.get("recorded") and st.button("I opened this trade on MT5"):
            st.success(cli.record_trade(settings))
        if sig and not sig.get("active"):
            st.caption(f"Last signal ended: {sig.get('ended')}")
        st.text(assistant.explain(snap))
        if snap.get("invalidation"):
            st.write("Invalid if:", snap["invalidation"])
        ind = snap["indicators"]
        if ind:
            st.subheader("Indicators (last completed H1 candle)")
            st.dataframe(pd.DataFrame([{k: round(v, 5) for k, v in ind.items()}]), hide_index=True)
            st.caption("Candle patterns: " + (", ".join(snap.get("patterns", [])) or "none"))
        st.subheader("News")
        if snap["news"]:
            if snap["news"]["ok"]:
                st.success(snap["news"]["message"])
            else:
                st.warning(snap["news"]["message"])
            for e in snap["news"]["upcoming"]:
                st.write(f"{local(e['time'])} - {e['currency']} - {e['title']}")
        else:
            st.warning("News status unknown")

    with chart_tab:
        if m:
            try:
                data = adapter.market_data(datetime.now(timezone.utc))
                st.plotly_chart(chart(data.h1, "H1 (setup)"), key="h1")
                st.plotly_chart(chart(data.h4, "H4 (context)"), key="h4")
            except DataUnavailable as exc:
                st.warning(str(exc))
        else:
            st.info("No live data, so no chart is shown.")

    with risk_tab:
        r = snap["risk"]
        if not r:
            st.warning("Risk data unavailable, so signals are blocked.")
        else:
            show_risk(r)

    with learn_tab:
        term = st.selectbox("Explain a term", list(assistant.GLOSSARY))
        st.write(assistant.define(term))
        st.write("H4 gives broad direction. H1 gives the setup. At least two of trend, momentum and "
                 "price action must agree. MACD, RSI and Stochastic are similar, so together they count once.")
        st.caption(assistant.DISCLAIMER)

    with test_tab:
        path = settings.data_dir / "backtest_report.json"
        if not path.exists():
            st.info("No backtest yet. Run scripts\\backtest.ps1 (see the manual).")
            return
        rep = json.loads(path.read_text(encoding="utf-8"))
        st.write("**Historical results on your exported data. Past results do not predict future results.**")
        for w in rep["warnings"]:
            st.warning(w)
        st.dataframe(pd.DataFrame([rep["overall"], rep["in_sample_70pct"], rep["out_of_sample_30pct"]],
                                  index=["overall", "in sample", "out of sample"]).astype(str))
        curve = settings.data_dir / "backtest_equity.csv"
        if curve.exists():
            st.line_chart(pd.read_csv(curve, parse_dates=["time"]).set_index("time")["equity"])


live()
