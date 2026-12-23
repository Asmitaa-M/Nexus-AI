# One-time setup on Windows PowerShell. Run from the project root:  .\scripts\setup.ps1
$ErrorActionPreference = "Stop"
python -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env; Write-Host "Created .env (mock mode, no API key needed)." }
python scripts\generate_scenarios.py
Write-Host "Setup complete. Start everything with:  .\scripts\run_all.ps1"
