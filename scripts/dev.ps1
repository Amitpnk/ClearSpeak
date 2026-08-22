# Start both halves of ClearSpeak in one window.
# The API runs on :8000, Vite on :5173 and proxies /api to it.

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

$venvPy = Join-Path $root 'apps\api\.venv\Scripts\python.exe'
if (-not (Test-Path $venvPy)) {
    Write-Host "Not set up yet. Run .\scripts\setup.ps1 first." -ForegroundColor Red
    exit 1
}

Write-Host "Starting ClearSpeak..." -ForegroundColor Cyan

$api = Start-Process -PassThru -NoNewWindow -FilePath $venvPy `
    -ArgumentList '-m', 'uvicorn', 'clearspeak.main:app', '--host', '127.0.0.1', '--port', '8000' `
    -WorkingDirectory (Join-Path $root 'apps\api')

Start-Sleep -Seconds 2
Write-Host "  API  http://127.0.0.1:8000" -ForegroundColor Green
Write-Host "  UI   http://localhost:5173" -ForegroundColor Green
Write-Host ""

try {
    Push-Location (Join-Path $root 'apps\web')
    npm run dev
} finally {
    Pop-Location
    if ($api -and -not $api.HasExited) {
        Stop-Process -Id $api.Id -Force -ErrorAction SilentlyContinue
    }
}
