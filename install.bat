@echo off
if not exist "%~dp0install.ps1" goto zip
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0install.ps1" %*
if errorlevel 1 goto wait
timeout /t 20 >nul 2>nul
exit /b 0
:zip
echo.
echo  Please unpack the whole zip first: right-click it, choose "Extract All",
echo  then double-click install.bat in the new folder.
:wait
echo.
pause
exit /b 1
