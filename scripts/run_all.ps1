# Starts the API (port 8000) in a second window and the dashboard (port 8501) here.  Run from the project root.
$ErrorActionPreference = "Stop"
.\.venv\Scripts\Activate.ps1
Start-Process powershell -ArgumentList "-NoExit", "-Command", ".\.venv\Scripts\Activate.ps1; uvicorn app.main:app --port 8000"
Write-Host "API docs: http://localhost:8000/docs   Dashboard: http://localhost:8501"
streamlit run frontend\streamlit_app.py
