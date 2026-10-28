# Destroy the M1 k3d cluster. The OpenTelemetry demo goes with it.
$ErrorActionPreference = "Stop"
$tools = Join-Path $env:LOCALAPPDATA "sentinel-tools"
if (Test-Path $tools) {
    $env:PATH = "$tools;$env:PATH"
}
if (-not (Get-Command k3d -ErrorAction SilentlyContinue)) {
    throw "k3d is not on PATH"
}
k3d cluster delete sentinel
Write-Host "k3d cluster sentinel deleted"
