@echo off
rem Double-click to build dist\IcarusServerManager.exe
cd /d "%~dp0"
where py >nul 2>nul && (py -3 build_exe.py %*) || (python build_exe.py %*)
echo.
pause
