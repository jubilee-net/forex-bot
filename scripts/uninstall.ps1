# Removes the virtual environment. Your .env and data folder are kept.
Set-Location (Split-Path $PSScriptRoot -Parent)
if (Test-Path ".venv") { Remove-Item -Recurse -Force ".venv" }
Write-Host "Removed .venv. Delete the project folder to remove everything else."
