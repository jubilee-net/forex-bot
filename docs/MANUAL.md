# ForexPilot AI - Beginner's Manual

DEMO / SIGNALS ONLY. You decide and place any demo trade yourself in MT5.

## 1. Words you need
| Word | Meaning |
|---|---|
| Pip | 0.0001 on EURUSD |
| Spread | Ask minus bid; a cost on each trade |
| Lot | Trade size; 1.00 is usually 100,000 EUR |
| Candle | Open, high, low, close of one time period |
| H1 / H4 | 1-hour / 4-hour candles |
| EMA | Average that weights recent prices more |
| RSI | 0-100 momentum gauge; above 70 or below 30 is stretched |
| MACD | Momentum from two EMAs |
| Stochastic | Position of the close inside the recent range |
| ATR | Typical candle movement; sets stop distance |
| Stop-loss / take-profit | Exit price for a loss / a gain |
| Reward:risk | Planned gain divided by planned loss |
| Drawdown | Fall from the highest equity |

## 2. Install
1. Install **Python 3.13** from python.org and tick "Add python.exe to PATH". Check: `py -3.13 --version`.
2. Install **VS Code** and its Python extension.
3. Open the Exness MT5 desktop terminal and log in to your **demo** account.
4. Right-click Market Watch, choose Show All, and confirm `EURUSDm` is listed.
5. Unzip the project, then:
```powershell
cd "$HOME\Documents\forexpilot"
code .
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```
You never type your MT5 password into this project. It reads the terminal that is already logged in.

## 3. Daily use
| Task | Command |
|---|---|
| Check the connection | `scripts\check.ps1` |
| Dashboard | `scripts\run_dashboard.ps1` |
| Alert loop | `scripts\run_monitor.ps1` |
| Tests | `scripts\run_tests.ps1` |
| Backtest | `scripts\backtest.ps1` |

Run each with `powershell -ExecutionPolicy Bypass -File <script>`. Ctrl+C stops a running one.
The dashboard refreshes every 15 seconds and only works while its window is open.

After placing a demo trade by hand, click **I opened this trade on MT5**. Use the lot, stop-loss and
take-profit shown. The app cannot set them for you.

## 4. News calendar (needed for signals)
The included MT5 *service* exports MetaTrader's own economic calendar. It has no trading functions.
1. In MT5: File > Open Data Folder. Open `MQL5\Services`.
2. Copy `mql5\ForexPilotCalendar.mq5` there.
3. Press F4 (MetaEditor), open the file, press F7. It must compile with 0 errors.
4. Back in MT5 open Navigator (Ctrl+N), right-click **Services**, Refresh, then Add service
   `ForexPilotCalendar` and start it.
5. Run `check.ps1`. It should say `News filter active (mt5)`.

If you see "calendar file is out of date", the service is stopped. If it will not compile, copy the
error text and keep signals blocked until it is fixed.

**Manual alternative:** set `FP_NEWS_PROVIDER=manual` and create `data\calendar_manual.csv` using
`docs\calendar_manual.example.csv`. All times need a UTC offset. `generated_utc` must be under 24 hours old.
Listing no events tells the app there are none, so check a trusted calendar carefully.

## 5. How a decision is made
1. **H4 filter:** EMA20 above EMA50 and close above EMA50 means up (reverse for down). Mixed means NO TRADE.
2. **H1 groups:** trend (EMA alignment), momentum (2 of MACD, RSI, Stochastic, counted once),
   price action (engulfing, hammer, shooting star).
3. **Score:** H4 35 + trend 25 + momentum 25 + price action 15. Needs at least two H1 groups and 75.
4. **Vetoes:** RSI at or beyond 70 (buy) or 30 (sell), an opposing pattern, or a doji.

The score counts agreeing rules. It is **not** a probability of winning.

A signal comes from a completed H1 candle, expires when the next H1 candle closes, and ends early if a
filter fails, price reaches the stop, or price drifts more than 0.5 ATR. It is not reissued for that candle.

## 6. Risk rules
- **Per trade:** 0.25% of current equity. If the minimum lot would exceed it, the setup is rejected.
- **Stop:** larger of 1.5 x ATR, the broker stop level and 5 pips.
- **Target:** at least 2:1 after commission and slippage. Spread is included through the entry price.
- **Daily loss:** USD 100. The app uses the worse of (starting equity minus current equity) and
  (today's closed result plus floating). "Today" is the Nairobi date. If the app was not running at
  midnight, starting equity is the first value it sees that day. A new trade's risk must also fit.
- **Open exposure:** 1 position or pending order, on any symbol.
- **Trades per day:** 2. The higher of your confirmations and new positions seen in MT5 history.
- **Losing streak:** 2 losing closed positions (after costs) pauses until you review. A new day does not clear it.
  A winning close before the pause resets the count.
- **Drawdown:** 5% below the high-water mark pauses until you review. The mark starts at the larger of
  USD 10,000 and your equity. Clearing it sets the mark to current equity.
- A pause never closes or changes a position.
- Deposits or withdrawals on the demo account distort these numbers. Review the risk tab afterwards.

Clear pauses on the Risk tab, or with `.\.venv\Scripts\python.exe -m forexpilot.cli ack-losses`
(or `ack-drawdown`).

### Risk state
`data\risk_state.json` is signed. If it is damaged or edited, signals stop. Check your MT5 history first,
then run `...python.exe -m forexpilot.cli reset-state`. The old files are kept as `.bak`. A reset forgets
pauses, so do not use it to skip one. Signing detects damage and casual edits, not a determined edit.

## 7. Settings (`.env`)
| Setting | Meaning | Allowed |
|---|---|---|
| FP_SYMBOL | Instrument | EURUSDm only |
| FP_INITIAL_REFERENCE_USD | Base for daily loss | positive |
| FP_RISK_PER_TRADE_PCT | Risk per trade | up to 0.25 |
| FP_MAX_DAILY_LOSS_PCT | Daily limit | up to 1.0 |
| FP_MAX_OPEN_POSITIONS | Positions + orders | 1 |
| FP_MIN_REWARD_RISK | Target ratio | 2.0 or more |
| FP_MAX_CONSECUTIVE_LOSSES | Streak pause | 1-2 |
| FP_MAX_TRADES_PER_DAY | Daily trades | 1-2 |
| FP_MAX_DRAWDOWN_PCT | Drawdown pause | up to 5 |
| FP_MAX_SPREAD_PIPS | Spread filter | up to 2 |
| FP_ATR_STOP_MULTIPLIER | Stop = ATR x this | 0.5-10 |
| FP_MIN_STOP_PIPS | Smallest stop | 0 or more |
| FP_MIN_RULE_SCORE | Score needed (default 75) | 75-100 |
| FP_MAX_ENTRY_DRIFT_ATR | Drift that ends a signal (0.5) | 0 or more |
| FP_COMMISSION_PER_LOT_USD | Round-trip commission | check your account |
| FP_SLIPPAGE_PIPS | Assumed slippage | 0 or more |
| FP_SWAP_LONG_PIPS / FP_SWAP_SHORT_PIPS | Overnight cost, backtest only; negative = you pay | check MT5 specification |
| FP_BROKER_UTC_OFFSET_HOURS | Server time minus UTC | -12 to 14 |
| FP_MAX_TICK_AGE_SECONDS | Stale price limit (60) | 5-300 |
| FP_LONDON_SESSION / FP_NEWYORK_SESSION | Local hours; either is enough | HH:MM-HH:MM |
| FP_WEEK_OPEN_NY / FP_WEEK_CLOSE_NY | Sunday start / Friday stop, New York time | HH:MM |
| FP_BLOCKED_DATES | Holidays (not detected automatically) | YYYY-MM-DD,... |
| FP_NEWS_PROVIDER | mt5, manual, none | none blocks signals |
| FP_NEWS_FILE | Custom calendar path | optional |
| FP_NEWS_BLACKOUT_MINUTES | Before and after news | 30 or more |
| FP_NEWS_MAX_AGE_MINUTES | MT5 export freshness (10) | 1-60 |
| FP_DATA_DIR | Where local files go | folder path |

Thin liquidity around the 17:00 New York rollover and holidays is normal: check Exness's published hours.

## 8. Source code overview
| File | Job |
|---|---|
| forexpilot/config.py | Loads settings and rejects unsafe ones |
| forexpilot/indicators.py | EMA, RSI, MACD, Stochastic, ATR |
| forexpilot/patterns.py | Candlestick patterns |
| forexpilot/strategy.py | Rules and score |
| forexpilot/risk.py | Stop, target, lot size |
| forexpilot/limits.py | Daily loss, drawdown, trade and streak rules |
| forexpilot/state.py | Signed, locked risk state |
| forexpilot/sessions.py | Sessions and weekends with daylight saving |
| forexpilot/news.py | News blackout |
| forexpilot/mt5_adapter.py | Read-only MT5 access; order functions blocked |
| forexpilot/engine.py | Runs all checks and tracks the signal |
| forexpilot/backtest.py | Historical simulation |
| forexpilot/assistant.py | Plain-English explanations from fixed templates (no AI model) |
| forexpilot/whatsapp.py | Alerts and webhook |
| forexpilot/cli.py | Commands and alert loop |
| dashboard.py | Streamlit screen |
| mql5/ForexPilotCalendar.mq5 | Calendar export service |
| tests/ | Automated tests using a simulated MT5 |

## 9. Backtesting and forward testing
`scripts\backtest.ps1` downloads up to 20,000 H1 candles (raise "Max bars in chart" in MT5 options for more)
and writes `data\backtest_report.json` and `backtest_equity.csv`.
It reports trades, win rate, expectancy, profit factor, drawdown, average win and loss, a 70/30 chronological
split and four periods. Nothing is optimised, so the split only shows whether results are stable.

Limits: no historical news unless you pass `--news file.csv`; H4 is built from H1; intrabar order is unknown;
spread, slippage, swap and commission are assumptions; the drawdown pause stops the test (use
`--ignore-drawdown-pause` to see past it).

Then **forward test on demo for at least four weeks**. Write down every signal and why you did or did not take it.
Four weeks cannot prove profitability.

## 10. WhatsApp (optional)
Use only Meta's official Cloud API.

**Before registering your number:** a number registered directly to the Cloud API normally cannot keep
working in the WhatsApp Business app. "Coexistence" keeps both, but needs a supported onboarding flow or
provider and has limits. Start with Meta's free **test number**, and do not migrate your own number yet.

Setup:
1. developers.facebook.com > My Apps > create a business app > add WhatsApp.
2. Add your own phone as an allowed recipient of the test number.
3. Put into `.env`: access token, phone number ID, recipient (digits only, 254...), and the API version
   shown in your dashboard (like `vNN.0`). The temporary token expires, usually within a day.
4. `...python.exe -m forexpilot.cli send-test`. "Accepted" is not proof of delivery; check your phone.
5. Run `run_monitor.ps1` for alerts.

Free-form messages only work within 24 hours of your last message to the number. For alerts outside that,
create an approved template whose body has one variable and set `WHATSAPP_TEMPLATE_NAME`.
Meta may charge for messages; check its current pricing.

Commands (inbound, optional): add `WHATSAPP_APP_SECRET` and a random `WHATSAPP_VERIFY_TOKEN` of 16+
characters. Run `run_monitor.ps1` and `run_webhook.ps1`. Give Meta an **HTTPS** address that forwards to
`http://127.0.0.1:8000/webhook` (a tunnel such as Cloudflare Tunnel), then subscribe to `messages`.
Forward only that path, and never expose the dashboard.
Commands: STATUS, SIGNAL, ANALYSE, RISK, REPORT, HELP, EXPLAIN RSI. They only read.

## 11. Troubleshooting
| Message | Fix |
|---|---|
| running scripts is disabled | Use the `powershell -ExecutionPolicy Bypass -File ...` form |
| Python 3.13 was not found | Reinstall Python with the launcher |
| Cannot connect to the MT5 terminal | Open MT5, log in, run both as the same Windows user (not one as admin) |
| Symbol cannot be selected | Show All in Market Watch |
| Price is stale / market closed | Normal at weekends; otherwise check internet |
| Price time is in the future / candles not aligned | Set FP_BROKER_UTC_OFFSET_HOURS; sync the PC clock |
| Not enough history / gap in candles | Open H1 and H4 charts and scroll back; holidays can cause gaps |
| NEWS CHECK UNAVAILABLE | Section 4 |
| NOT a demo account | Log in to the demo account |
| Risk state ... Manual review | Section 6 |
| NO TRADE for days | Expected when conditions are not met |

## 12. Uninstall
Stop running windows, stop and delete the MT5 service, run `scripts\uninstall.ps1`, then delete the folder.
Revoke any WhatsApp token in Meta.

## 13. Security
Never commit `.env`. Use a private GitHub repository. Keep the dashboard on 127.0.0.1 (the script does).
