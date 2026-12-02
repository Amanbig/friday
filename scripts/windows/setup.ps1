<#
Friday setup for Windows, from a source checkout. Safe to re-run.
  scripts\windows\setup.ps1              install packages and download the voice and speech models
  scripts\windows\setup.ps1 -NoModels    packages only (the models download on first run instead)
Or double-click setup.bat, which runs this without changing PowerShell's script policy.
(PortAudio comes inside the sounddevice package on Windows, so there is nothing else to install.)
#>
param([switch]$NoModels)
$ErrorActionPreference = "Stop"
Set-Location (Join-Path $PSScriptRoot "..\..")

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    Write-Host "Friday uses uv to install Python and its packages. Install it with:"
    Write-Host '  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"'
    Write-Host "then open a new terminal and run this script again."
    exit 1
}

uv sync
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
if (-not $NoModels) {
    uv run python -m friday.assets
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
}

Write-Host ""
Write-Host "Setup complete. Next:"
Write-Host "  scripts\windows\run.bat                  double-click to start Friday (no console window)"
Write-Host "  scripts\windows\run.ps1                  start Friday and see its messages"
Write-Host "  scripts\windows\run.ps1 --text           type instead of speak"
Write-Host "  scripts\windows\autostart.ps1            start Friday when you log in (-Remove to undo)"
Write-Host "Allow microphone access if Windows asks (Settings > Privacy > Microphone)."
Write-Host "Add an API key: right-click the HUD > Settings. Or install Ollama for a local model."
