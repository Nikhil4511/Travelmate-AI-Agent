# Start API, worker and frontend in three windows (no Docker for the app).
# Usage (project root):  powershell -ExecutionPolicy Bypass -File scripts\run_local.ps1
$root = Split-Path -Parent $PSScriptRoot
$envFile = Join-Path $root "backend\.env"
if (-not (Test-Path $envFile)) { Write-Host "backend\.env missing. Run: python scripts\generate_env.py ; Copy-Item .env backend\.env"; exit 1 }
$redis = ((Get-Content $envFile | Where-Object { $_ -match '^REDIS_URL=' }) -replace '^REDIS_URL=', '').Trim().Trim('"')
if (-not $redis) { Write-Host "REDIS_URL not set in backend\.env"; exit 1 }
$bpy = Join-Path $root ".venv-backend\Scripts\python.exe"
$fpy = Join-Path $root ".venv-frontend\Scripts\python.exe"
Start-Process powershell -ArgumentList "-NoExit","-Command","cd '$root\backend'; & '$bpy' -m uvicorn app.main:create_app --factory --reload --port 8000"
Start-Process powershell -ArgumentList "-NoExit","-Command","cd '$root\backend'; `$env:REDIS_URL='$redis'; & '$bpy' -m arq app.workers.worker.WorkerSettings"
Start-Process powershell -ArgumentList "-NoExit","-Command","cd '$root\frontend'; `$env:API_BASE_URL='http://127.0.0.1:8000'; & '$fpy' -m streamlit run app.py"
Write-Host "Started 3 windows. Open http://localhost:8501 . Then run: python scripts\doctor.py"
