@echo off
setlocal
cd /d "%~dp0.." || exit /b 1
rem This command starts the optional service stack. The local Studio only needs Python.
if not exist ".env" (
    copy /-y ".env.example" ".env" >nul || exit /b 1
    echo Created .env from the example. Review its settings before any provider run.
)
docker compose up -d --wait --wait-timeout 120 postgres redis api
if errorlevel 1 (
    echo Backend startup failed. Check docker compose ps and docker compose logs.
    exit /b 1
)
echo Backend ready at http://localhost:8000/docs
echo For the standalone T2 simulator, run FBA.cmd studio.
exit /b 0
