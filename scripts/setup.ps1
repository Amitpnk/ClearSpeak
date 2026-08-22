# ClearSpeak setup.
#
# Creates the Python 3.12 venv and installs both halves of the app.
# The default `python` on many Windows boxes is an older 3.8, which cannot run
# faster-whisper -- so we resolve 3.12 explicitly rather than trusting PATH.

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot

Write-Host "ClearSpeak setup" -ForegroundColor Cyan
Write-Host ""

# ---- Python 3.12
$py = $null
foreach ($candidate in @('3.12', '3.13', '3.11')) {
    try {
        $found = & py "-V:$candidate" -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $found) { $py = $found.Trim(); break }
    } catch {}
}
if (-not $py) {
    Write-Host "Python 3.11+ not found. Install it, then re-run:" -ForegroundColor Red
    Write-Host "  winget install Python.Python.3.12"
    exit 1
}
Write-Host "Python: $py" -ForegroundColor Green

$venv = Join-Path $root 'apps\api\.venv'
if (-not (Test-Path $venv)) {
    Write-Host "Creating venv..."
    & $py -m venv $venv
}

$venvPy = Join-Path $venv 'Scripts\python.exe'
Write-Host "Installing Python dependencies (this takes a few minutes)..."
& $venvPy -m pip install --upgrade pip --quiet
& $venvPy -m pip install -r (Join-Path $root 'apps\api\requirements.txt')

# ---- ffmpeg
$ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $ffmpeg) {
    Write-Host ""
    Write-Host "ffmpeg not on PATH. Installing via winget..." -ForegroundColor Yellow
    winget install --id Gyan.FFmpeg -e --accept-source-agreements --accept-package-agreements --disable-interactivity
    Write-Host "Installed. ClearSpeak also probes the winget install path directly," -ForegroundColor Green
    Write-Host "so you do not need to restart your terminal." -ForegroundColor Green
} else {
    Write-Host "ffmpeg: $($ffmpeg.Source)" -ForegroundColor Green
}

# ---- Frontend
Write-Host ""
Write-Host "Installing frontend dependencies..."
Push-Location (Join-Path $root 'apps\web')
npm install
Pop-Location

Write-Host ""
Write-Host "Setup complete. Start ClearSpeak with:" -ForegroundColor Cyan
Write-Host "  .\scripts\dev.ps1"
Write-Host ""
Write-Host "Optional: ML denoise for Studio Sound (large, ~2GB download):"
Write-Host "  apps\api\.venv\Scripts\pip install -r apps\api\requirements-ml.txt"
