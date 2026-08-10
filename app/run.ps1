$ErrorActionPreference = "Stop"

$AppRoot = Split-Path -Parent $MyInvocation.MyCommand.Path
$CanonicalLauncher = Join-Path $AppRoot "scripts\run.ps1"

if (-not (Test-Path -LiteralPath $CanonicalLauncher)) {
  throw "Canonical app launcher not found at $CanonicalLauncher."
}

& $CanonicalLauncher @args
