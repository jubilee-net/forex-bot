# Exports history from MT5, then backtests it
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path ".venv\Scripts\python.exe")) { Write-Error "Run scripts\install.ps1 first"; exit 1 }
.\.venv\Scripts\python.exe -m forexpilot.cli export-data
if ($LASTEXITCODE -ne 0) { exit 1 }
.\.venv\Scripts\python.exe -m forexpilot.cli backtest
