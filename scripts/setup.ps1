# Podsmith developer setup (MASTER_PROMPT §14.2)
# Usage: powershell -ExecutionPolicy Bypass -File scripts/setup.ps1
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root

function Check($name, $ok, $hint) {
  if ($ok) { Write-Host "  [ok] $name" -ForegroundColor Green }
  else { Write-Host "  [missing] $name — $hint" -ForegroundColor Yellow }
}

Write-Host "Checking prerequisites..."
$node = Get-Command node -ErrorAction SilentlyContinue
Check 'Node.js 24+' ($node -and ((node --version) -match '^v2[4-9]')) 'Install Node 24 LTS from nodejs.org'
$uv = Get-Command uv -ErrorAction SilentlyContinue
Check 'uv' $uv 'Install: powershell -c "irm https://astral.sh/uv/install.ps1 | iex"'
$smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
Check 'NVIDIA driver (nvidia-smi)' $smi 'Install the latest NVIDIA Studio/Game Ready driver'
if ($smi) { nvidia-smi --query-gpu=name,memory.total --format=csv,noheader }

$ffmpeg = Get-Command ffmpeg -ErrorAction SilentlyContinue
if (-not $ffmpeg) {
  $wingetFf = Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\Gyan.FFmpeg*\*\bin\ffmpeg.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($wingetFf) { $ffmpeg = $wingetFf }
}
if (-not $ffmpeg) {
  $answer = Read-Host "FFmpeg (shared build) not found. Install with winget now? [Y/n]"
  if ($answer -eq '' -or $answer -match '^[Yy]') {
    winget install --id Gyan.FFmpeg.Shared -e --accept-source-agreements --accept-package-agreements
  }
} else { Check 'FFmpeg' $true '' }

if (-not ($node -and $uv)) { throw "Install the missing prerequisites and re-run." }

Write-Host "Installing npm packages..."
npm install
if (-not (Test-Path node_modules\electron\dist\electron.exe)) {
  Write-Host "Fetching Electron binary..."
  node node_modules\electron\install.js
}

Write-Host "Creating Python environments (backend, engine SDK, mock engine)..."
uv python install 3.12
uv sync --project backend --python 3.12
uv sync --project engines/mock --python 3.12

Write-Host ""
Write-Host "Done. Start the app with:  npm run dev" -ForegroundColor Green
Write-Host "Then install real speech engines from Settings -> Engines."
