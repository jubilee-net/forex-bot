# Visible alert loop (Ctrl+C to stop)
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path ".venv\Scripts\python.exe")) { Write-Error "Run scripts\install.ps1 first"; exit 1 }
.\.venv\Scripts\python.exe -m forexpilot.cli monitor
