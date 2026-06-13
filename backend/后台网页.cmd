@echo off
setlocal

set "BACKEND_DIR=%~dp0"
set "DOCS_URL=http://127.0.0.1:8000/docs"
set "HEALTH_URL=http://127.0.0.1:8000/api/health"
set "PYTHON_CMD=python"

where python >nul 2>nul
if errorlevel 1 (
    where py >nul 2>nul
    if errorlevel 1 (
        echo Python was not found. Please install Python or add it to PATH.
        pause
        exit /b 1
    )
    set "PYTHON_CMD=py -3"
)

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "try { Invoke-RestMethod '%HEALTH_URL%' -TimeoutSec 2 | Out-Null; exit 0 } catch { exit 1 }"

if errorlevel 1 (
    echo Starting backend at http://127.0.0.1:8000 ...
    start "Baokuanwenan Backend" /D "%BACKEND_DIR%" cmd /k "%PYTHON_CMD% -m uvicorn app.main:app --host 127.0.0.1 --port 8000"

    echo Waiting for backend to be ready...
    powershell -NoProfile -ExecutionPolicy Bypass -Command ^
        "$url='%HEALTH_URL%'; for ($i=0; $i -lt 30; $i++) { try { Invoke-RestMethod $url -TimeoutSec 1 | Out-Null; exit 0 } catch { Start-Sleep -Seconds 1 } }; exit 1"

    if errorlevel 1 (
        echo Backend did not respond yet. Check the backend command window for errors.
        start "" "%DOCS_URL%"
        pause
        exit /b 1
    )
) else (
    echo Backend is already running.
)

start "" "%DOCS_URL%"
echo Opened %DOCS_URL%
