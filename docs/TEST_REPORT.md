# Test report - 29 December 2026

Environment: Linux, Python 3.13.18. **Not run on Windows and not connected to a real MT5 terminal.**

## Passed (actually run)
| Check | Result |
|---|---|
| Automated test suite (pytest) | 71 passed, 0 failed |
| EMA, RSI, ATR, Stochastic against TA-Lib | match; MACD matches TA-Lib closely after warm-up (seeding differs on short series) |
| End to end with SIMULATED MT5: check, export-data, backtest, dashboard | ran without exceptions |
| Windows wheels for Python 3.13 (win_amd64) | download succeeded |
| PowerShell scripts | parsed with PowerShell 7.4, 0 errors (not executed) |

Covered by tests: indicator math, no look-ahead, patterns, strategy rules, lot sizing, limit caps, daily
loss with floating P&L, rollover, losing streak, drawdown, state tampering, sessions and daylight saving,
weekends, news blackout and fail-closed, spread, stale data, demo-only and currency checks, one signal per
candle, expiry time, blocked order functions, backtest stop-first and daily limits, webhook signature,
allow-list, replay and rate limit.

## Failed during development, then fixed
- WhatsApp webhook rejected valid requests (FastAPI request type was not resolved).
- Some tests had unrealistic data (ATR too large to size a trade).

## Needs live verification by you
- [ ] install.ps1 on your Windows laptop (tests must pass there too)
- [ ] check.ps1 against Exness demo: symbol data, server offset, candle times
- [ ] Lot size and risk USD compared with MT5's own calculator
- [ ] Compare EMA/RSI/ATR with your MT5 charts (small differences from history length are normal;
      MT5's built-in RSI/ATR/MACD formulas can differ)
- [ ] ForexPilotCalendar.mq5 compiles and runs (it has NOT been compiled)
- [ ] Friday close, Monday open and holiday behaviour
- [ ] Backtest on your real history (no real-data results exist yet)
- [ ] WhatsApp send, template and webhook (never run against Meta)
- [ ] Four-week demo forward test

The simulated-data backtest is a software check only and says nothing about profit.
