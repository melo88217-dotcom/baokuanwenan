$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$AppId = "baokuanwenan-frontend"
$FrontendPorts = @(5173, 51730, 51731, 51732, 51733)
$BackendPorts = @(8000, 8010, 8011, 8012, 8013, 8014, 8015)

function Test-Port {
    param(
        [Parameter(Mandatory = $true)][int]$Port
    )

    try {
        $client = New-Object Net.Sockets.TcpClient
        $async = $client.BeginConnect("127.0.0.1", $Port, $null, $null)
        $ready = $async.AsyncWaitHandle.WaitOne(500)
        if (-not $ready) {
            $client.Close()
            return $false
        }
        $client.EndConnect($async)
        $client.Close()
        return $true
    } catch {
        return $false
    }
}

function Get-PortOwner {
    param(
        [Parameter(Mandatory = $true)][int]$Port
    )

    $connection = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue | Select-Object -First 1
    if (-not $connection) {
        return $null
    }

    return Get-CimInstance Win32_Process -Filter "ProcessId = $($connection.OwningProcess)" -ErrorAction SilentlyContinue
}

function Test-FrontendApp {
    param(
        [Parameter(Mandatory = $true)][int]$Port
    )

    try {
        $response = Invoke-WebRequest -Uri "http://127.0.0.1:$Port/" -UseBasicParsing -TimeoutSec 2
        return $response.Content -like "*$AppId*"
    } catch {
        return $false
    }
}

function Test-FrontendBackendProxy {
    param(
        [Parameter(Mandatory = $true)][int]$Port
    )

    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
        return $response.service -eq "baokuanwenan-backend"
    } catch {
        return $false
    }
}

function Test-BackendApp {
    param(
        [Parameter(Mandatory = $true)][int]$Port
    )

    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:$Port/api/health" -TimeoutSec 2
        return $response.service -eq "baokuanwenan-backend"
    } catch {
        return $false
    }
}

function Resolve-BackendPort {
    foreach ($port in $BackendPorts) {
        if ((Test-Port -Port $port) -and (Test-BackendApp -Port $port)) {
            Write-Host "Backend is already running for this project at http://127.0.0.1:$port/."
            return $port
        }
    }

    foreach ($port in $BackendPorts) {
        if (Test-Port -Port $port) {
            $owner = Get-PortOwner -Port $port
            if ($owner) {
                Write-Host "Backend port $port is occupied by another local service:"
                Write-Host "  PID $($owner.ProcessId): $($owner.CommandLine)"
            } else {
                Write-Host "Backend port $port is occupied by another service."
            }
            continue
        }
        return $port
    }

    throw "No free backend port found. Close another local service or add more ports in scripts\start_web.ps1."
}

function Resolve-FrontendPort {
    foreach ($port in $FrontendPorts) {
        if ((Test-Port -Port $port) -and (Test-FrontendApp -Port $port)) {
            if (Test-FrontendBackendProxy -Port $port) {
                Write-Host "Frontend is already running for this project at http://127.0.0.1:$port/."
                return $port
            }
            Write-Host "Port $port has this project's frontend, but its API proxy is not ready. A fresh frontend port will be used."
        }
    }

    foreach ($port in $FrontendPorts) {
        if (Test-Port -Port $port) {
            $owner = Get-PortOwner -Port $port
            if ($owner) {
                Write-Host "Port $port is occupied by another local project:"
                Write-Host "  PID $($owner.ProcessId): $($owner.CommandLine)"
            } else {
                Write-Host "Port $port is occupied by another service."
            }
            continue
        }
        return $port
    }

    throw "No free frontend port found. Close another local dev server or add more ports in scripts\start_web.ps1."
}

function Require-Command {
    param(
        [Parameter(Mandatory = $true)][string]$Name,
        [Parameter(Mandatory = $true)][string]$Message
    )

    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw $Message
    }
}

Write-Host ""
Write-Host "Baokuanwenan local web launcher"
Write-Host "Project: $Root"
Write-Host ""

if (-not (Test-Path (Join-Path $BackendDir "app\main.py"))) {
    throw "Missing backend\app\main.py. Please keep this launcher in the project root."
}

if (-not (Test-Path (Join-Path $FrontendDir "package.json"))) {
    throw "Missing frontend\package.json. Please keep this launcher in the project root."
}

$PythonCommand = "python"
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $PythonCommand = "py -3"
    } else {
        throw "Python was not found. Please install Python or add it to PATH."
    }
}

Require-Command -Name "npm" -Message "npm was not found. Please install Node.js or add it to PATH."

$BackendPort = Resolve-BackendPort
$BackendUrl = "http://127.0.0.1:$BackendPort"
$BackendDocsUrl = "$BackendUrl/docs"

if (Test-BackendApp -Port $BackendPort) {
    Write-Host "Using existing backend for this project at $BackendUrl"
} else {
    Write-Host "Starting backend at $BackendUrl ..."
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k", "$PythonCommand -m uvicorn app.main:app --host 127.0.0.1 --port $BackendPort" -WorkingDirectory $BackendDir
}

Write-Host "Waiting for the backend to be ready..."
for ($i = 0; $i -lt 45; $i++) {
    if (Test-BackendApp -Port $BackendPort) {
        break
    }
    Start-Sleep -Seconds 1
}

if (-not (Test-BackendApp -Port $BackendPort)) {
    throw "Backend did not become ready at $BackendUrl. Check the Backend command window for errors."
}

$FrontendPort = Resolve-FrontendPort
$AppUrl = "http://127.0.0.1:$FrontendPort/"

if (Test-FrontendApp -Port $FrontendPort) {
    Write-Host "Using existing frontend for this project at $AppUrl"
} else {
    Write-Host "Starting frontend at $AppUrl ..."
    $FrontendCommand = "set VITE_BACKEND_URL=$BackendUrl&& set VITE_API_BASE_URL=/api&& if not exist node_modules (npm install) else (echo Dependencies already installed.) && npm run dev -- --host 127.0.0.1 --port $FrontendPort --strictPort"
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k", $FrontendCommand -WorkingDirectory $FrontendDir
}

Write-Host "Waiting for the backend and website to be ready..."
for ($i = 0; $i -lt 45; $i++) {
    if ((Test-BackendApp -Port $BackendPort) -and (Test-FrontendApp -Port $FrontendPort) -and (Test-FrontendBackendProxy -Port $FrontendPort)) {
        Start-Process $AppUrl
        Start-Process $BackendDocsUrl
        Write-Host ""
        Write-Host "Opened $AppUrl"
        Write-Host "Opened $BackendDocsUrl"
        Write-Host "Keep the Backend and Frontend windows open while using the site."
        exit 0
    }
    Start-Sleep -Seconds 1
}

Start-Process $AppUrl
Start-Process $BackendDocsUrl
Write-Host ""
Write-Host "Opened $AppUrl"
Write-Host "Opened $BackendDocsUrl"
Write-Host "If the page still cannot connect, check the Backend and Frontend windows for errors."
