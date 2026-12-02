<#
Start Friday on Windows, with its messages in this console. Extra arguments go to Friday,
e.g. scripts\windows\run.ps1 --text   (see --help). Double-click run.bat to start it without a console.
#>
Set-Location (Join-Path $PSScriptRoot "..\..")
$python = ".venv\Scripts\python.exe"
if (-not (Test-Path $python)) {
    Write-Host "Run scripts\windows\setup.ps1 (or double-click setup.bat) first."
    exit 1
}
& $python -m friday @args
exit $LASTEXITCODE
