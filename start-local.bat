@echo off
setlocal

set "ROOT_DIR=%~dp0"
if "%ROOT_DIR:~-1%"=="\" set "ROOT_DIR=%ROOT_DIR:~0,-1%"

echo ========================================================
echo   Starting Edge Vision Store Monitoring System (Local)
echo ========================================================

REM Safely stop only python/node processes listening on ports 8000 or 5173
powershell -NoProfile -Command "$ports = 8000,5173; foreach ($p in $ports) { Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $proc = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; if ($proc -and $proc.ProcessName -in @('python','python3','node')) { Write-Host ('Stopping old ' + $proc.ProcessName + ' (PID ' + $proc.Id + ') on port ' + $p); Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } } }"

timeout /t 1 /nobreak >nul

REM Ensure backend data directories exist and seed coco_classes.json
if not exist "%ROOT_DIR%\backend\data\models" mkdir "%ROOT_DIR%\backend\data\models"
if not exist "%ROOT_DIR%\backend\data\videos" mkdir "%ROOT_DIR%\backend\data\videos"
if not exist "%ROOT_DIR%\backend\data\archives" mkdir "%ROOT_DIR%\backend\data\archives"
if not exist "%ROOT_DIR%\backend\data\logs" mkdir "%ROOT_DIR%\backend\data\logs"
if not exist "%ROOT_DIR%\backend\data\alerts" mkdir "%ROOT_DIR%\backend\data\alerts"
if not exist "%ROOT_DIR%\backend\data\matplotlib" mkdir "%ROOT_DIR%\backend\data\matplotlib"
if not exist "%ROOT_DIR%\backend\data\coco_classes.json" (
    copy /Y "%ROOT_DIR%\backend\coco_classes.json" "%ROOT_DIR%\backend\data\coco_classes.json" >nul
)

REM Add winget FFmpeg to PATH if ffmpeg is not already found
where ffmpeg >nul 2>nul
if errorlevel 1 (
    for /d %%D in ("%LOCALAPPDATA%\Microsoft\WinGet\Packages\Gyan.FFmpeg*") do (
        for /d %%B in ("%%D\ffmpeg-*") do (
            if exist "%%B\bin\ffmpeg.exe" set "PATH=%%B\bin;%PATH%"
        )
    )
)

set "MPLCONFIGDIR=%ROOT_DIR%\backend\data\matplotlib"

REM Check Python virtual environment
if not exist "%ROOT_DIR%\backend\.venv\Scripts\python.exe" (
    echo [ERROR] Python virtual environment not found at backend\.venv
    echo Run setup first. See README.md for details.
    pause
    exit /b 1
)

echo [1/2] Starting FastAPI Backend on http://0.0.0.0:8000 (LAN + localhost) ...
start "EdgeVision Backend" cmd /k "cd /d ""%ROOT_DIR%\backend"" && .venv\Scripts\python.exe -m uvicorn main:app --host 0.0.0.0 --port 8000"

timeout /t 3 /nobreak >nul

echo [2/2] Starting SvelteKit Frontend on http://localhost:5173 ...
if exist "%ROOT_DIR%\build\index.js" (
    echo       Using optimized production build ^(low CPU/RAM, no Vite watcher^)
    start "EdgeVision Frontend" cmd /k "cd /d ""%ROOT_DIR%"" && set HOST=0.0.0.0&& set PORT=5173&& set ORIGIN=http://localhost:5173&& set LOCUS_API_URL=http://127.0.0.1:8000&& node build"
) else (
    echo       Production build not found; starting Vite dev server
    start "EdgeVision Frontend" cmd /k "cd /d ""%ROOT_DIR%"" && pnpm.cmd run dev:frontend -- --host 0.0.0.0 --port 5173"
)

echo.
echo Edge Vision Store Monitoring System is starting:
echo   - Frontend App : http://localhost:5173
echo   - Login Page   : http://localhost:5173/login
echo   - Demo Account : demo@edgevision.local / DemoUser123!
echo   - Backend API  : http://127.0.0.1:8000
echo   - API Docs     : http://127.0.0.1:8000/api/docs
echo.
echo Use stop-local.bat to stop both servers.
endlocal
