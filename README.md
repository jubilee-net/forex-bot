# ForexPilot AI

**DEMO / SIGNALS ONLY.** EURUSDm analysis for an Exness MT5 demo account. It never places, changes or closes orders.
Not financial advice. No signal is a guarantee, and nothing here shows the strategy makes money.

## Quick start (Windows PowerShell)

1. Install Python 3.13 and open your MT5 terminal, logged in to the DEMO account.
2. In this folder:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
powershell -ExecutionPolicy Bypass -File scripts\check.ps1
powershell -ExecutionPolicy Bypass -File scripts\run_dashboard.ps1
```

`check.ps1` will report "NEWS CHECK UNAVAILABLE" and signals stay blocked until you set up the calendar
(manual, section 4).

- Beginner's manual: [docs/MANUAL.md](docs/MANUAL.md)
- Test report: [docs/TEST_REPORT.md](docs/TEST_REPORT.md)
