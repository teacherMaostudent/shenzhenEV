@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0workbench\start.ps1" %*
set "STATUS=%ERRORLEVEL%"
pause
exit /b %STATUS%
