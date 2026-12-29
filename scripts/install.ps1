# Creates .venv, installs packages, copies .env and runs the tests.
$ErrorActionPreference = "Stop"
Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path ".venv\Scripts\python.exe")) {
    py -3.13 -m venv .venv
    if ($LASTEXITCODE -ne 0) { throw "Python 3.13 was not found. Install it, then run this again." }
}
$py = ".\.venv\Scripts\python.exe"
& $py -m pip install --upgrade pip
if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed" }
& $py -m pip install -r requirements-dev.txt
if ($LASTEXITCODE -ne 0) { throw "Package install failed" }
if (-not (Test-Path ".env")) { Copy-Item ".env.example" ".env"; Write-Host "Created .env" }
& $py -m pytest -q
if ($LASTEXITCODE -ne 0) { throw "Tests failed. Do not use the app until they pass." }
Write-Host "Installed. DEMO / SIGNALS ONLY." -ForegroundColor Green
