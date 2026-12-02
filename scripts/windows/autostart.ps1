<#
Start Friday when you log in (adds Friday to HKCU\...\Run, without a console window). -Remove undoes it.
Same as Settings > Interface > "Start Friday when I log in".
#>
param([switch]$Remove)
Set-Location (Join-Path $PSScriptRoot "..\..")
$python = ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "Run scripts\windows\setup.ps1 (or double-click setup.bat) first."
    exit 1
}
if ($Remove) { & $python -m friday --remove-autostart } else { & $python -m friday --install-autostart }
exit $LASTEXITCODE
