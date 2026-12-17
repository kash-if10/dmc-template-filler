# Build "DMC Template Filler.exe" (single file, no console window) into .\dist
# Usage:  powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot

if (-not (Test-Path .venv)) { python -m venv .venv }
.\.venv\Scripts\python -m pip install --upgrade pip
.\.venv\Scripts\python -m pip install -e ".[gui,dev]"

.\.venv\Scripts\pyinstaller --noconfirm --clean --onefile --windowed `
    --name "DMC Template Filler" `
    --paths src `
    --add-data "src/dmc_fill/ui;dmc_fill/ui" `
    run_dmc_fill.py

Write-Host "Built: dist\DMC Template Filler.exe"
