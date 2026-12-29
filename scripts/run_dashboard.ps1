# Opens the dashboard on this PC only
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path ".venv\Scripts\python.exe")) { Write-Error "Run scripts\install.ps1 first"; exit 1 }
.\.venv\Scripts\python.exe -m streamlit run dashboard.py --server.address 127.0.0.1 --browser.gatherUsageStats false
