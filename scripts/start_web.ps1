$ErrorActionPreference = "Stop"

$Root = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$BackendDir = Join-Path $Root "backend"
$FrontendDir = Join-Path $Root "frontend"
$AppId = "baokuanwenan-frontend"
$FrontendPorts = @(5173, 51730, 51731, 51732, 51733)
$BackendPort = 8000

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

function Test-BackendApp {
    try {
        $response = Invoke-RestMethod -Uri "http://127.0.0.1:$BackendPort/api/health" -TimeoutSec 2
        return $response.service -eq "baokuanwenan-backend"
    } catch {
        return $false
    }
}

function Resolve-FrontendPort {
    foreach ($port in $FrontendPorts) {
        if ((Test-Port -Port $port) -and (Test-FrontendApp -Port $port)) {
            Write-Host "Frontend is already running for this project at http://127.0.0.1:$port/."
            return $port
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

if (Test-Port -Port $BackendPort) {
    if (Test-BackendApp) {
        Write-Host "Backend is already running for this project."
    } else {
        $owner = Get-PortOwner -Port $BackendPort
        if ($owner) {
            Write-Host "Backend port $BackendPort is occupied by another local service:"
            Write-Host "  PID $($owner.ProcessId): $($owner.CommandLine)"
        } else {
            Write-Host "Backend port $BackendPort is occupied by another service."
        }
        throw "Close the service using port $BackendPort, then run this launcher again."
    }
} else {
    Write-Host "Starting backend at http://127.0.0.1:$BackendPort ..."
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k", "$PythonCommand -m uvicorn app.main:app --host 127.0.0.1 --port $BackendPort" -WorkingDirectory $BackendDir
}

$FrontendPort = Resolve-FrontendPort
$AppUrl = "http://127.0.0.1:$FrontendPort/"

if (Test-FrontendApp -Port $FrontendPort) {
    Write-Host "Using existing frontend for this project at $AppUrl"
} else {
    Write-Host "Starting frontend at $AppUrl ..."
    Start-Process -FilePath "cmd.exe" -ArgumentList "/k", "if not exist node_modules (npm install) else (echo Dependencies already installed.) && npm run dev -- --host 127.0.0.1 --port $FrontendPort --strictPort" -WorkingDirectory $FrontendDir
}

Write-Host "Waiting for the website to be ready..."
for ($i = 0; $i -lt 45; $i++) {
    if (Test-FrontendApp -Port $FrontendPort) {
        Start-Process $AppUrl
        Write-Host ""
        Write-Host "Opened $AppUrl"
        Write-Host "Keep the Backend and Frontend windows open while using the site."
        exit 0
    }
    Start-Sleep -Seconds 1
}

Start-Process $AppUrl
Write-Host ""
Write-Host "Opened $AppUrl"
Write-Host "If the page still cannot connect, check the Backend and Frontend windows for errors."
