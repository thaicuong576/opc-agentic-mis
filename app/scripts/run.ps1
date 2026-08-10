param(
  [int]$Port = 8000,
  [string]$EnvFile = "",
  [string]$RuntimeDb = "",
  [string]$DocumentStorage = "",
  [switch]$Restart,
  [switch]$NoBrowser
)

$ErrorActionPreference = "Stop"

$ScriptRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$AppRoot = (Resolve-Path (Split-Path -Parent $ScriptRoot)).Path
Set-Location $AppRoot

$LocalPython = Join-Path $AppRoot ".venv\Scripts\python.exe"
$RepositoryRoot = Split-Path -Parent $AppRoot
$SharedPython = Join-Path $RepositoryRoot ".venv\Scripts\python.exe"
$Python = @($LocalPython, $SharedPython) |
  Where-Object { Test-Path -LiteralPath $_ } |
  Select-Object -First 1
if (-not $Python) {
  throw "Python venv not found. Checked $LocalPython and $SharedPython."
}

$RuntimeRoot = Join-Path $AppRoot "runtime"
$PidDirectory = Join-Path $RuntimeRoot "pids"
$PidFile = Join-Path $PidDirectory "demo-$Port.json"
$Url = "http://127.0.0.1:$Port"
$HealthUrl = "$Url/health"

function Test-DemoHealth {
  try {
    $response = Invoke-RestMethod -Uri $HealthUrl -Method Get -TimeoutSec 2
    return $response.status -eq "ok"
  }
  catch {
    return $false
  }
}

function Get-DemoListener {
  return Get-NetTCPConnection -LocalAddress "127.0.0.1" -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
    Select-Object -First 1
}

function Read-OwnedServerMetadata {
  if (-not (Test-Path -LiteralPath $PidFile)) {
    return $null
  }
  try {
    $metadata = Get-Content -LiteralPath $PidFile -Raw | ConvertFrom-Json
    if (
      [string]$metadata.app_root -ne $AppRoot -or
      [int]$metadata.port -ne $Port
    ) {
      return $null
    }
    return $metadata
  }
  catch {
    return $null
  }
}

function Test-OwnedDemoServer {
  param($Listener, $Metadata)
  if (-not $Listener -or -not $Metadata) {
    return $false
  }
  $OwnedProcessId = [int]$Metadata.process_id
  if ([int]$Listener.OwningProcess -ne $OwnedProcessId) {
    return $false
  }
  $process = Get-CimInstance Win32_Process -Filter "ProcessId = $OwnedProcessId" -ErrorAction SilentlyContinue
  return (
    $process -and
    $process.CommandLine -and
    $process.CommandLine.Contains("uvicorn") -and
    $process.CommandLine.Contains("backend.api.app:app")
  )
}

$listener = Get-DemoListener
$metadata = Read-OwnedServerMetadata
if ($listener) {
  if (-not (Test-OwnedDemoServer -Listener $listener -Metadata $metadata)) {
    throw "Port $Port is owned by another process or worktree. No process was stopped."
  }
  if (-not $Restart -and (Test-DemoHealth)) {
    if (-not $NoBrowser) {
      Start-Process $Url
    }
    Write-Host "OPC Agentic MIS is already running at $Url (PID $($metadata.process_id))."
    exit 0
  }
  Stop-Process -Id ([int]$metadata.process_id) -Force
  Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
}
elseif (Test-Path -LiteralPath $PidFile) {
  Remove-Item -LiteralPath $PidFile -Force
}

New-Item -ItemType Directory -Path $PidDirectory -Force | Out-Null
$env:PYTHONPATH = Join-Path $AppRoot "backend\core"
if ($EnvFile) {
  $ResolvedEnvFile = (Resolve-Path -LiteralPath $EnvFile).Path
}
if ($RuntimeDb) {
  $env:OPC_RUNTIME_DB_PATH = [System.IO.Path]::GetFullPath($RuntimeDb)
}
if ($DocumentStorage) {
  $env:OPC_DOCUMENT_STORAGE_PATH = [System.IO.Path]::GetFullPath($DocumentStorage)
}

$arguments = @(
  "-m",
  "uvicorn",
  "backend.api.app:app",
  "--host",
  "127.0.0.1",
  "--port",
  "$Port"
)
if ($EnvFile) {
  $arguments += @("--env-file", $ResolvedEnvFile)
}

$server = Start-Process -WindowStyle Hidden -PassThru -FilePath $Python -ArgumentList $arguments -WorkingDirectory $AppRoot
@{
  process_id = $server.Id
  launcher_process_id = $server.Id
  port = $Port
  app_root = $AppRoot
  started_at = [DateTimeOffset]::Now.ToString("o")
} | ConvertTo-Json | Set-Content -LiteralPath $PidFile -Encoding UTF8

$ready = $false
foreach ($attempt in 1..45) {
  Start-Sleep -Seconds 1
  if ($server.HasExited) {
    Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
    throw "OPC Agentic MIS server exited before becoming healthy."
  }
  if (Test-DemoHealth) {
    $ready = $true
    break
  }
}

if (-not $ready) {
  Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
  throw "OPC Agentic MIS server did not become healthy within 45 seconds."
}

$activeListener = Get-DemoListener
if (-not $activeListener) {
  Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
  throw "Health endpoint responded but no listener was found on port $Port."
}
$ListenerProcessId = [int]$activeListener.OwningProcess
$listenerProcess = Get-CimInstance Win32_Process -Filter "ProcessId = $ListenerProcessId" -ErrorAction SilentlyContinue
if (
  -not $listenerProcess -or
  -not $listenerProcess.CommandLine -or
  -not $listenerProcess.CommandLine.Contains("uvicorn") -or
  -not $listenerProcess.CommandLine.Contains("backend.api.app:app") -or
  (
    $ListenerProcessId -ne $server.Id -and
    [int]$listenerProcess.ParentProcessId -ne $server.Id
  )
) {
  Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
  Remove-Item -LiteralPath $PidFile -Force -ErrorAction SilentlyContinue
  throw "Healthy listener ownership could not be tied to the launched server."
}
@{
  process_id = $ListenerProcessId
  launcher_process_id = $server.Id
  port = $Port
  app_root = $AppRoot
  started_at = [DateTimeOffset]::Now.ToString("o")
} | ConvertTo-Json | Set-Content -LiteralPath $PidFile -Encoding UTF8

if (-not $NoBrowser) {
  Start-Process $Url
}
Write-Host "OPC Agentic MIS started at $Url"
Write-Host "PID: $ListenerProcessId"
Write-Host "App: $AppRoot"
Write-Host "Runtime DB: $($env:OPC_RUNTIME_DB_PATH)"
