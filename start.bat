@echo off
setlocal
title KJS Leads - starter
cd /d "%~dp0"

rem ==== Settings (change if you like) ====
set "LEADS_ADMIN_TOKEN=kjs-test-123"
set "LEADS_DATABASE_URL=sqlite:///%LOCALAPPDATA:\=/%/kjs_leads_test.db"
set "AGENT_STORE_PATH=%LOCALAPPDATA%\kjs_agent_test.db"
set "AGENT_WEBSITE_URL=http://localhost:8000"
rem Headless browser for JavaScript websites (needs: pip install -r agent\requirements-browser.txt)
set "AGENT_BROWSER=1"
rem ========================================

set "PY=%~dp0.venv\Scripts\python.exe"
if not exist "%PY%" (
  echo Python environment not found: %PY%
  echo Create it first - see README.md, "Try it on this PC".
  pause & exit /b 1
)
if not exist "%~dp0frontend\node_modules" (
  echo Installing website packages, one time only...
  pushd "%~dp0frontend" & call npm install & popd
)

rem Shared secret between website and agent: created once on this PC, never typed in chat.
set "SECRET_FILE=%LOCALAPPDATA%\kjs_leads_secret.txt"
if not exist "%SECRET_FILE%" "%PY%" -c "import secrets;print(secrets.token_hex(32))" > "%SECRET_FILE%"
set /p LEADS_AGENT_SECRET=<"%SECRET_FILE%"
set "AGENT_SECRET=%LEADS_AGENT_SECRET%"

rem Send to portal: on when the KJS website runs on this PC (backend on port 8001) and the secret file exists.
rem The same secret is LEAD_AGENT_SECRET in kjs-global-site\.env. Without the file, Send to portal stays off.
set "PORTAL_SECRET_FILE=%LOCALAPPDATA%\kjs_portal_secret.txt"
if exist "%PORTAL_SECRET_FILE%" (
  set /p LEADS_PORTAL_SECRET=<"%PORTAL_SECRET_FILE%"
  set "LEADS_PORTAL_URL=http://127.0.0.1:8001"
)

rem Don't start a second copy if one is already running.
netstat -ano | findstr /r /c:":8000 .*LISTENING" >nul && (
  echo The Leads backend is already running on port 8000.
  echo Close the three KJS windows first if you want to restart them.
  start "" http://localhost:5173
  timeout /t 5 >nul & exit /b 0
)

echo Starting 1/3: website backend...
start "KJS 1 - Backend" /d "%~dp0backend" cmd /k ""%PY%" -m uvicorn app.main:app --port 8000"
timeout /t 4 /nobreak >nul

echo Starting 2/3: Leads pages...
start "KJS 2 - Leads pages" /d "%~dp0frontend" cmd /k "npm run dev"

echo Starting 3/3: agent...
start "KJS 3 - Agent" /d "%~dp0agent" cmd /k ""%PY%" -m kjs_agent serve"

timeout /t 6 /nobreak >nul
start "" http://localhost:5173
echo.
echo All three are running in their own windows.
echo Login token: %LEADS_ADMIN_TOKEN%
echo To stop: close the three "KJS" windows (or press Ctrl+C in each).
timeout /t 15 >nul
