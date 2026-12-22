@echo off
setlocal

echo ========================================================
echo   Stopping Edge Vision Store Monitoring System (Local)
echo ========================================================

REM Safely stop only python/node processes listening on ports 8000 or 5173
powershell -NoProfile -Command "$ports = 8000,5173; foreach ($p in $ports) { Get-NetTCPConnection -LocalPort $p -State Listen -ErrorAction SilentlyContinue | ForEach-Object { $proc = Get-Process -Id $_.OwningProcess -ErrorAction SilentlyContinue; if ($proc -and $proc.ProcessName -in @('python','python3','node')) { Write-Host ('Stopping ' + $proc.ProcessName + ' (PID ' + $proc.Id + ') on port ' + $p); Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue } } }"

echo Edge Vision servers stopped safely.
endlocal
