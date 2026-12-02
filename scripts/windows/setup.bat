@echo off
rem Double-click to set Friday up. Runs setup.ps1 without changing PowerShell's script policy.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
pause
