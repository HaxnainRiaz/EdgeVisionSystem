# Edge Vision — Windows Setup Script
# Safe, idempotent setup reusing existing Python, Node.js, Git, and FFmpeg installations.

$ErrorActionPreference = "Stop"
$RootDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $RootDir

Write-Host "=========================================================" -ForegroundColor Cyan
Write-Host "  Edge Vision — Retail Intelligence Setup (Windows)" -ForegroundColor Cyan
Write-Host "=========================================================" -ForegroundColor Cyan

# 1. Check required tools
foreach ($tool in @("python", "node", "git", "ffmpeg")) {
    $found = Get-Command $tool -ErrorAction SilentlyContinue
    if ($found) {
        Write-Host "[OK] $tool found at $($found.Source)" -ForegroundColor Green
    } else {
        Write-Host "[WARN] $tool not found on PATH." -ForegroundColor Yellow
    }
}

# 2. Ensure backend data directories exist
$dirs = @(
    "backend\data\models",
    "backend\data\videos",
    "backend\data\archives",
    "backend\data\logs",
    "backend\data\alerts",
    "backend\data\matplotlib"
)
foreach ($d in $dirs) {
    New-Item -ItemType Directory -Force -Path $d | Out-Null
}
if (-not (Test-Path "backend\data\coco_classes.json")) {
    Copy-Item "backend\coco_classes.json" "backend\data\coco_classes.json" -Force
}

# 3. Backend runtime virtual environment
if (-not (Test-Path "backend\.venv\Scripts\python.exe")) {
    Write-Host "[SETUP] Creating backend virtual environment..." -ForegroundColor Cyan
    python -m venv backend\.venv
    & "backend\.venv\Scripts\pip.exe" install --upgrade pip
    & "backend\.venv\Scripts\pip.exe" install -r backend\requirements-dev.txt
} else {
    Write-Host "[OK] Reusing existing backend\.venv" -ForegroundColor Green
}

# 4. Verify baseline ONNX model
if (-not (Test-Path "backend\data\models\yolo11n.onnx")) {
    Write-Host "[SETUP] Downloading baseline yolo11n.onnx..." -ForegroundColor Cyan
    & "backend\.venv\Scripts\python.exe" -c "import httpx; r = httpx.get('https://github.com/kongesque/locus-vision/releases/download/models-v1/yolo11n.onnx', follow_redirects=True, timeout=120); r.raise_for_status(); open('backend/data/models/yolo11n.onnx', 'wb').write(r.content)"
} else {
    Write-Host "[OK] Baseline model yolo11n.onnx already present" -ForegroundColor Green
}

# 5. Frontend packages
if (-not (Test-Path "node_modules")) {
    Write-Host "[SETUP] Installing frontend dependencies..." -ForegroundColor Cyan
    if (Get-Command "pnpm.cmd" -ErrorAction SilentlyContinue) {
        pnpm.cmd install
    } else {
        npm.cmd install
    }
} else {
    Write-Host "[OK] Reusing existing node_modules" -ForegroundColor Green
}

Write-Host ""
Write-Host "Setup complete! Start the app with: start.bat" -ForegroundColor Green
