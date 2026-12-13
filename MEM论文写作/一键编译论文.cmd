@echo off
setlocal
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\thesis\build-thesis.ps1"
set "build_status=%ERRORLEVEL%"
if "%build_status%"=="0" (
    echo.
    echo Build complete. See the PDF path above.
) else (
    echo.
    echo Build failed. Check the error above.
)
if /i not "%~1"=="--no-pause" pause
exit /b %build_status%
