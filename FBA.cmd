@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if "%~1"=="" goto :studio
if /I "%~1"=="studio" goto :studio
if /I "%~1"=="check" goto :check
if /I "%~1"=="start" goto :start
if /I "%~1"=="stop" goto :stop
if /I "%~1"=="status" goto :status
echo FBA studio  - Run the local T2 GUI and open a browser. No Docker needed.
echo FBA check   - Recompute all nine included replays.
echo FBA start   - Start the separate Docker backend.
echo FBA stop    - Stop the Docker backend.
echo FBA status  - Show Docker service status.
if /I "%~1"=="--help" exit /b 0
exit /b 2

:studio
call FBA-Studio.cmd
exit /b %ERRORLEVEL%
:check
call FBA-Studio.cmd --check
exit /b %ERRORLEVEL%
:start
call "scripts\fba-start.bat"
exit /b %ERRORLEVEL%
:stop
docker compose down
exit /b %ERRORLEVEL%
:status
docker compose ps
exit /b %ERRORLEVEL%
